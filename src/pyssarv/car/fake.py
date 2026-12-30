"""A pretend VESC and LiDAR, with a simulated car behind them.

They listen on the network and speak like the real ones, so everything but the wiring can be
tried without a car.
"""

from __future__ import annotations

import contextlib
import math
import socket
import struct
import threading
from dataclasses import dataclass
from typing import Any, ClassVar, Literal

import numpy as np

from pyssarv.car.hokuyo import scip
from pyssarv.car.hokuyo.scanner import PORT as LIDAR_PORT
from pyssarv.car.vesc import Vesc, protocol, settings
from pyssarv.car_specs import CarSpecs, CarSpecsModule
from pyssarv.core import Inputs, Module, ModuleParams, Runtime, param, rate
from pyssarv.maps import Track
from pyssarv.messages import CarState, DriveCommand, Scan
from pyssarv.sim.lidar import Lidar
from pyssarv.sim.physics import PHYSICS

VESC_PORT = LIDAR_PORT + 1
HARDWARE = "PySSARV fake"  # what the VESC says it is
_QUIET_S = 3.0  # after this, a program that says nothing has gone
_ROLLING = 0.4  # m/s^2, how fast the car slows down on its own
_GRAVITY = 9.80665
_STORED = {number: kind for kind, number in protocol.STORE.items()}


@dataclass(frozen=True)
class Order:
    """The last thing that the motor was told."""

    kind: Literal["speed", "push", "brake"]
    value: float  # m/s or A


@dataclass(frozen=True)
class Turned:
    """What a VESC knows about its motor."""

    distance: float
    current: float
    timed_out: bool


class Motor(Module):
    """Moves the simulated car as a VESC moves a real one, and stops it when told nothing."""

    inputs: ClassVar = {
        "order": Order, "servo": float, "true_state": CarState, "car_specs": CarSpecs,
    }  # fmt: skip
    outputs: ClassVar = {"command": DriveCommand, "turned": Turned}

    class Params(ModuleParams):
        rate_hz: float = rate(200.0)
        timeout: float = param(0.15, min=0.02, max=5.0, unit="s", help="Without an order.")
        timeout_brake: float = param(
            10.0, min=0.0, max=60.0, unit="A", help="Then it brakes with this."
        )
        push: float = param(
            0.2, min=0.01, max=2.0, unit="m/s^2 per A", help="What each ampere does to the car."
        )
        chase: float = param(
            8.0, min=0.5, max=50.0, unit="1/s", help="The same as speed_gain of the physics."
        )

    def __init__(self, params: Any = None) -> None:
        super().__init__(params)
        self._distance = 0.0
        self._last: float | None = None

    def step(self, inputs: Inputs, now: float) -> dict[str, Any]:
        p, order = self.params, inputs["order"]
        speed = inputs["true_state"].speed if inputs["true_state"] else 0.0
        self._distance += speed * (now - self._last if self._last is not None else 0.0)
        self._last = now
        timed_out = inputs.age("order") > p.timeout
        if order is None or timed_out:
            order = Order("brake", p.timeout_brake)
        if order.kind == "speed":
            wanted, current = order.value, abs(order.value - speed) * p.chase / p.push
        else:
            current = order.value
            slowing = _ROLLING + (abs(current) * p.push if order.kind == "brake" else 0.0)
            pushing = current * p.push if order.kind == "push" else 0.0
            wanted = speed - math.copysign(min(abs(speed), slowing / p.chase), speed)
            wanted += pushing / p.chase
        return {
            "command": DriveCommand(wanted, inputs["servo"] or 0.0),
            "turned": Turned(self._distance, min(current, 60.0), timed_out),
        }


class FakeCar:
    """A simulated car that can only be reached through its VESC and its LiDAR.

    `vesc` and `lidar` can be unplugged and plugged in again, to see what happens then.
    """

    def __init__(
        self,
        track: Track,
        host: str = "127.0.0.1",
        lidar_port: int = LIDAR_PORT,
        vesc_port: int = VESC_PORT,
        calibration: Vesc.Params | None = None,
    ) -> None:
        self.runtime = Runtime()
        self.runtime.add("car_specs", CarSpecsModule)
        self.runtime.add("motor", Motor)
        self.runtime.add("physics", PHYSICS, "single_track")
        self.runtime.add("laser", Lidar)
        _ = track.distance, track.depths  # slow the first time
        self.runtime.publish("track", track)
        self.vesc = FakeVesc(self.runtime, host, vesc_port, calibration or Vesc.Params())
        self.lidar = FakeLidar(self.runtime, host, lidar_port)

    @property
    def state(self) -> CarState | None:
        latest = self.runtime.read("true_state")
        return latest.value if latest else None

    def __enter__(self) -> FakeCar:
        self.runtime.start()
        self.vesc.start()
        self.lidar.start()
        return self

    def __exit__(self, *_: object) -> None:
        self.vesc.close()
        self.lidar.close()
        self.runtime.stop()


class _Device:
    """Listens on a port, and talks to one program at a time."""

    def __init__(self, runtime: Runtime, host: str, port: int) -> None:
        self.runtime = runtime
        self.plugged = True
        self._listening = socket.create_server((host, port), backlog=1)
        self._listening.settimeout(0.1)
        self.port = self._listening.getsockname()[1]
        self._open = True
        self._thread = threading.Thread(target=self._serve, name=type(self).__name__, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def close(self) -> None:
        self._open = False
        self._thread.join(5.0)
        self._listening.close()

    def talk(self, line: socket.socket) -> None:
        """Answer whoever is on the line, until `there` says that it is over."""
        raise NotImplementedError

    def there(self) -> bool:
        return self._open and self.plugged

    def _serve(self) -> None:
        while self._open:
            try:
                line, _ = self._listening.accept()
            except OSError:
                continue
            with line, contextlib.suppress(OSError):
                line.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                if self.plugged:
                    self.talk(line)


class FakeVesc(_Device):
    """Answers like a VESC with firmware 6.06."""

    def __init__(self, runtime: Runtime, host: str, port: int, calibration: Vesc.Params) -> None:
        super().__init__(runtime, host, port)
        self.calibration = calibration
        self.fault = 0
        self.settings = {
            protocol.MOTOR_SETTINGS: settings.changed(
                struct.pack(">BI479x", protocol.MOTOR_SETTINGS, 788332866),
                cut_start=10.2, cut_end=9.0, min_erpm=900, allow_braking=1, ramp=50000,
            ),
            protocol.APP_SETTINGS: settings.changed(
                struct.pack(">BI274x", protocol.APP_SETTINGS, 2099347128),
                timeout=1000 * Motor.Params().timeout, timeout_brake=Motor.Params().timeout_brake,
                servo_output=1, app=3,
            ),
        }  # fmt: skip
        self.forgets = False  # what it is told to store is gone after a restart
        self.restarts = True  # when it is told to
        self._stored = dict(self.settings)
        self._restarts = False
        self.received: dict[int, int] = {}  # how often each kind of message came

    @property
    def address(self) -> str:
        return f"tcp://127.0.0.1:{self.port}"

    def talk(self, line: socket.socket) -> None:
        packets, quiet, self._restarts = protocol.Packets(), 0.0, False
        line.settimeout(0.1)
        while self.there() and quiet < _QUIET_S and not self._restarts:
            try:
                data = line.recv(4096)
            except TimeoutError:
                quiet += 0.1
                continue
            if not data:
                return
            quiet = 0.0
            replies = [self._answer(message) for message in packets.feed(data)]
            line.sendall(b"".join(protocol.packet(one) for one in replies if one))

    def _answer(self, message: bytes) -> bytes:
        what, rest = message[0], message[1:]
        self.received[what] = self.received.get(what, 0) + 1
        if what == protocol.FIRMWARE:
            return bytes((what, 6, 6)) + HARDWARE.encode("ascii") + bytes(1 + 12 + 5)
        if what in self.settings:
            return self.settings[what]
        if what in _STORED:
            return self._store(bytes((_STORED[what],)) + rest)
        if what == protocol.RESTART and self.restarts:
            self.settings, self._restarts = dict(self._stored), True
        if what == protocol.VALUES:
            return self._values()
        if what == protocol.IMU and len(rest) == 2:
            return self._imu(rest)
        if what == protocol.SERVO and len(rest) == 2:
            (position,) = struct.unpack(">h", rest)
            self.runtime.publish("servo", self.calibration.angle(position / 1000))
        elif what in (protocol.RPM, protocol.CURRENT, protocol.BRAKE) and len(rest) == 4:
            (number,) = struct.unpack(">i", rest)
            if what == protocol.RPM:
                order = Order("speed", number / self.calibration.erpm)
            else:
                order = Order("push" if what == protocol.CURRENT else "brake", number / 1000)
            self.runtime.publish("order", order)
        return b""

    def _store(self, block: bytes) -> bytes:
        now = self.settings[block[0]]
        if len(block) != len(now) or block[:5] != now[:5]:
            return b""
        self.settings[block[0]] = block
        if not self.forgets:
            self._stored[block[0]] = block
        return bytes((protocol.STORE[block[0]],))

    def _values(self) -> bytes:
        state, turned = self.runtime.read("true_state"), self.runtime.read("turned")
        speed = state.value.speed if state else 0.0
        now = turned.value if turned else Turned(0.0, 0.0, True)
        steps = round(now.distance * self.calibration.erpm / 60 * 6)
        return bytes((protocol.VALUES,)) + struct.pack(
            ">2h 4i h i h 4i 2i B i B 3h 2i B",
            250, 250, round(now.current * 100), round(now.current * 20), 0, 0,
            0, round(speed * self.calibration.erpm), 118, 0, 0, 0, 0,
            steps, abs(steps), self.fault, 0, 1, 250, 250, 250, 0, 0, now.timed_out,
        )  # fmt: skip

    def _imu(self, fields: bytes) -> bytes:
        latest = self.runtime.read("true_state")
        pushed, turning = (0.0, 0.0, 1.0), 0.0
        if latest:
            car = latest.value
            pushed = (car.acceleration / _GRAVITY, car.speed * car.yaw_rate / _GRAVITY, 1.0)
            turning = math.degrees(car.yaw_rate)
        return bytes((protocol.IMU,)) + fields + struct.pack(">6f", *pushed, 0.0, 0.0, turning)


class FakeLidar(_Device):
    """Answers like a UST-10LX."""

    def __init__(self, runtime: Runtime, host: str, port: int) -> None:
        super().__init__(runtime, host, port)
        self.covered = False

    @property
    def address(self) -> str:
        return f"127.0.0.1:{self.port}"

    def talk(self, line: socket.socket) -> None:
        waiting, streaming, sent, quiet = b"", "", -1, 0.0
        while self.there() and (streaming or quiet < _QUIET_S):
            line.settimeout(0.002 if streaming else 0.1)
            try:
                data = line.recv(4096)
                if not data:
                    return
                *requests, waiting = (waiting + data).split(b"\n")
                quiet = 0.0
            except TimeoutError:
                requests = []
                quiet += 0.1
            line.settimeout(1.0)
            for asked in (one.decode("ascii", "replace") for one in requests):
                if asked[:2] in (scip.STOP, scip.SCANS):
                    streaming = asked if asked[:2] == scip.SCANS else ""
                line.sendall(self._answer(asked))
            scan = self.runtime.read("scan")
            if streaming and scan and scan.count != sent:
                sent = scan.count
                line.sendall(self._scan(streaming, scan.value, scan.time))

    def _answer(self, asked: str) -> bytes:
        if asked[:2] == scip.VERSION:
            about = ("VEND:Hokuyo Automatic Co., Ltd.", "PROD:PySSARV fake UST-10LX",
                     "FIRM:1.0", "PROT:SCIP 2.2", "SERI:0")  # fmt: skip
        elif asked[:2] == scip.SHAPE:
            about = ("MODL:UST-10LX", "DMIN:20", "DMAX:30000", "ARES:1440", "AMIN:0", "AMAX:1080",
                     "AFRT:540", "SCAN:2400")  # fmt: skip
        elif asked[:2] in (scip.STOP, scip.SCANS):
            about = ()
        else:
            return scip.reply(asked, "0E")
        return scip.reply(asked, scip.OK, *(f"{one};".encode("ascii") for one in about))

    def _scan(self, asked: str, scan: Scan, now: float) -> bytes:
        distances = np.round(scan.ranges * 1000).astype(int)
        distances[scan.ranges >= scan.max_range] = 65533
        if self.covered:
            distances[:] = 4
        return scip.scan_reply(asked, round(now * 1000), distances)
