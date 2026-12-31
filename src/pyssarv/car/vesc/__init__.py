"""The motor and the steering, through a VESC."""

from __future__ import annotations

import contextlib
import math
import time
from typing import Any, ClassVar, Literal

import numpy as np

from pyssarv.car.link import LinkError
from pyssarv.car.vesc import protocol, settings
from pyssarv.car.vesc.battery import Gauge
from pyssarv.car.vesc.board import Board, find
from pyssarv.car_specs import CarSpecs
from pyssarv.core import Inputs, Module, ModuleParams, param, rate
from pyssarv.messages import STALE_S, ControlState, Device, DriveCommand, Imu, Telemetry

_STILL = 0.05  # m/s, slower counts as standing
_SILENT_S = 0.5  # without an answer, the connection is given up
_RETRY_S = 1.0
_STOPPING_S = 1.5  # at most, when the module is closed
_LONGEST_STEP_S = 0.1  # time beyond this does not make it speed up more
_GRAVITY = 9.80665
_AXES = {
    f"{sign}{name}": tuple((-1.0 if sign else 1.0) * (i == at) for i in range(3))
    for at, name in enumerate("xyz")
    for sign in ("", "-")
}
Axis = Literal["x", "-x", "y", "-y", "z", "-z"]


class Vesc(Module):
    """Turns commands into motor speed and servo position, and reads what the VESC measures.

    It sends nothing before the first command, and nothing while the car is held from the start.
    When commands stop coming, and when it is closed, it brakes. If the connection breaks, the
    VESC's own timeout has to stop the car.
    A VESC with settings that do not suit a car gets no orders, such as one that is not allowed to
    brake, or that would drive on without its computer.
    """

    inputs: ClassVar = {"command": DriveCommand, "control": ControlState, "car_specs": CarSpecs}
    outputs: ClassVar = {"telemetry": Telemetry, "imu": Imu, "vesc": Device}
    outside = True

    class Params(ModuleParams):
        rate_hz: float = rate(100.0)
        port: str = param(
            "auto", help="Such as /dev/ttyACM0 or COM3. auto finds a VESC on USB by itself."
        )
        top_speed: float = param(
            1.0, min=0.1, max=20.0, step=0.1, unit="m/s", help="It never drives faster than this."
        )
        slowest: float = param(
            0.2, min=0.0, max=2.0, step=0.05, unit="m/s",
            help="Slowest speed at which the motor runs smoothly. Below half of it, the car stops.",
        )  # fmt: skip
        brake_current: float = param(
            5.0, min=0.0, max=60.0, step=0.5, unit="A", help="Stops the car, and keeps it still."
        )
        erpm_per_mps: float = param(
            4600.0, min=100.0, max=50000.0, step=10.0, unit="ERPM per m/s",
            help="How fast the motor turns for each m/s of the car.",
        )  # fmt: skip
        motor_reversed: bool = param(False, help="The car goes back when the motor turns forward.")
        servo_middle: float = param(
            0.5, min=0.0, max=1.0, step=0.005, help="Servo position with the wheels straight."
        )
        servo_left: float = param(
            0.2, min=0.0, max=1.0, step=0.005, help="Servo position all the way to the left."
        )
        servo_right: float = param(
            0.8, min=0.0, max=1.0, step=0.005, help="Servo position all the way to the right."
        )
        angle_left: float = param(
            0.25, min=0.05, max=1.0, step=0.005, unit="rad", help="Wheel angle there, on the left."
        )
        angle_right: float = param(
            0.25, min=0.05, max=1.0, step=0.005, unit="rad", help="Wheel angle there, on the right."
        )
        cells: int = param(
            0, min=0, max=24, help="How many the battery has. 0 works it out from the voltage."
        )
        imu_forward: Axis = param("x", help="Which way of the VESC points to the car's front.")
        imu_up: Axis = param("z", help="Which way of the VESC points up.")

        @property
        def erpm(self) -> float:
            """For each m/s, less than 0 if the motor is reversed."""
            return -self.erpm_per_mps if self.motor_reversed else self.erpm_per_mps

        def servo(self, angle: float) -> float:
            """The servo position for a wheel angle, or for the closest one it can reach."""
            left = angle > 0
            end = self.servo_left if left else self.servo_right
            share = min(abs(angle) / (self.angle_left if left else self.angle_right), 1.0)
            return self.servo_middle + share * (end - self.servo_middle)

        def angle(self, servo: float) -> float:
            """The wheel angle at a servo position."""
            off = servo - self.servo_middle
            left, right = self.servo_left - self.servo_middle, self.servo_right - self.servo_middle
            if off * left > 0:
                return min(off / left, 1.0) * self.angle_left
            return -min(off / right, 1.0) * self.angle_right if off * right > 0 else 0.0

        def in_car(self, raw: protocol.RawImu) -> Imu | None:
            """What the IMU measures, along the car. None if the two directions do not fit."""
            forward, up = np.array(_AXES[self.imu_forward]), np.array(_AXES[self.imu_up])
            if forward @ up:
                return None
            push = np.array(raw.acceleration) * _GRAVITY
            return Imu(
                yaw_rate=math.radians(float(up @ raw.turning)),
                forward=float(forward @ push),
                left=float(np.cross(up, forward) @ push),
                up=float(up @ push),
            )

    def __init__(self, params: Any = None) -> None:
        super().__init__(params)
        self._board: Board | None = None
        self._retry_at = -math.inf
        self._heard_at = 0.0
        self._last = 0.0
        self._speed = 0.0  # what the motor is told, on its way to what is asked
        self._measured = 0.0
        self._steering = 0.0  # where the front wheels should be by now
        self._moved = False  # it has been told to do something since it was connected
        self._unfit = ""  # why it must not drive
        self._cut_end = 0.0
        self._battery = Gauge()

    def params_changed(self, old: Any) -> None:
        if self.params.port != old.port:
            self.close()
        if self.params.cells != old.cells:
            self._battery = Gauge(self.params.cells, self._cut_end)

    def connect(self) -> Board:
        return Board(find(self.params.port))

    def step(self, inputs: Inputs, now: float) -> dict[str, Any] | None:
        try:
            if self._board is None:
                if now < self._retry_at:
                    return None
                self._board = self.connect()
                found = self._board.settings()
                self._unfit = settings.unfit(found)
                self._cut_end = found.get("cut_end", 0.0)
                self._battery = Gauge(self.params.cells, self._cut_end)
                self._heard_at = self._last = now
            answers = self._board.ask(
                protocol.VALUES, protocol.IMU, orders=self._orders(inputs, now)
            )
            if answers:
                self._heard_at = now
            elif now - self._heard_at > _SILENT_S:
                raise LinkError("silent", "the VESC does not answer any more")
            return self._read(self._board, answers, now)
        except (LinkError, protocol.ProtocolError) as error:
            self._forget()
            self._retry_at = now + _RETRY_S
            return {"vesc": Device(False, problem=str(error))}

    def close(self) -> None:
        board = self._board
        if board and self._moved:
            with contextlib.suppress(LinkError, protocol.ProtocolError):
                self._stop(board)
        self._forget()
        self._retry_at = -math.inf

    def _forget(self) -> None:
        if self._board:
            self._board.close()
        self._board = None
        self._speed = self._measured = 0.0
        self._moved = False

    def _orders(self, inputs: Inputs, now: float) -> tuple[bytes, ...]:
        elapsed = min(now - self._last, _LONGEST_STEP_S)
        self._last = now
        command, control = inputs["command"], inputs["control"]
        held = control is not None and control.held
        if command is None or self._unfit or (held and not self._moved):
            return ()
        if inputs.age("command") > STALE_S:
            command = DriveCommand(0.0, 0.0)
        car, p = inputs["car_specs"] or CarSpecs(), self.params
        servo = p.servo(_clip(command.steering, car.max_steering))
        self._steering += _clip(p.angle(servo) - self._steering, car.steering_speed * elapsed)
        self._moved = True
        return self._motor(command.speed, car, elapsed), protocol.servo(servo)

    def _motor(self, asked: float, car: CarSpecs, elapsed: float) -> bytes:
        """Move toward the asked speed as fast as the car may, and brake to a stop at the end."""
        p = self.params
        fastest = min(p.top_speed, car.max_speed)
        asked = _clip(asked, fastest)
        if abs(asked) < p.slowest:
            asked = 0.0 if abs(asked) < p.slowest / 2 else _signed(p.slowest, asked)
        if not self._speed and asked * self._measured > 0:
            self._speed = _clip(self._measured, fastest)  # it still rolls that way
        faster = asked * self._speed >= 0 and abs(asked) > abs(self._speed)
        limit = car.max_acceleration if faster else car.max_braking
        self._speed += _clip(asked - self._speed, limit * elapsed)
        slow = abs(self._speed) <= p.slowest
        turning_back = asked * self._measured < 0 and abs(self._measured) > _STILL
        if (slow and not asked) or (turning_back and (slow or asked * self._speed > 0)):
            self._speed = 0.0
            return protocol.brake(p.brake_current)
        speed = _signed(p.slowest, asked or self._speed) if slow else self._speed
        return protocol.rpm(speed * p.erpm)

    def _read(self, board: Board, answers: dict[int, bytes], now: float) -> dict[str, Any]:
        p, problem, out = self.params, "", {}
        if protocol.VALUES in answers:
            values = protocol.values(answers[protocol.VALUES])
            self._measured = values.erpm / p.erpm
            problem = protocol.fault_name(values.fault)
            out["telemetry"] = Telemetry(
                speed=self._measured,
                distance=values.steps / 6 / (p.erpm / 60),
                steering=self._steering,
                motor_current=values.motor_current,
                battery_current=values.battery_current,
                battery_voltage=values.battery_voltage,
                board_temperature=values.board_temperature,
                motor_temperature=values.motor_temperature,
                fault=problem,
                timed_out=values.timed_out,
                battery_charge=self._battery.update(
                    values.battery_voltage, values.battery_current, now
                ),
            )
        if protocol.IMU in answers:
            raw = protocol.imu(answers[protocol.IMU])
            imu = p.in_car(raw) if raw else None
            if imu:
                out["imu"] = imu
            elif raw:
                problem = problem or "imu_forward and imu_up are along the same axis"
        if self._unfit:
            problem = f"it does not drive, since {self._unfit}. To fix that: pyssarv vesc set"
        return {**out, "vesc": Device(True, str(board.firmware), problem)}

    def _stop(self, board: Board) -> None:
        """Brake until the car stands, then let go of the motor.

        If that takes too long, the VESC goes on by itself with its timeout.
        """
        ahead = protocol.servo(self.params.servo_middle)
        until = time.monotonic() + _STOPPING_S
        while time.monotonic() < until:
            orders = [protocol.brake(self.params.brake_current), ahead]
            answers = board.ask(protocol.VALUES, orders=orders)
            if answers:
                values = protocol.values(answers[protocol.VALUES])
                if abs(values.erpm / self.params.erpm) < _STILL:
                    board.ask(protocol.VALUES, orders=[protocol.current(0.0)])
                    return
            time.sleep(0.01)


def _clip(value: float, limit: float) -> float:
    return max(-limit, min(limit, value))


def _signed(size: float, like: float) -> float:
    return math.copysign(size, like)
