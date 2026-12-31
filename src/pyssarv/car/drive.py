"""The real car: its motor, its steering, its LiDAR, and the gamepad on its computer."""

from __future__ import annotations

import math
import sys
from typing import Any, ClassVar

from pyssarv.car.deadman import Deadman
from pyssarv.car.fake import HARDWARE
from pyssarv.car.gamepad.module import Gamepad
from pyssarv.car.hokuyo import Hokuyo
from pyssarv.car.link import LinkError
from pyssarv.car.look import open_floor, rings
from pyssarv.car.vesc import Vesc
from pyssarv.car.vesc.board import Board
from pyssarv.car_specs import CarSpecs
from pyssarv.core import ConfigStore, Family, Inputs, Module, ModuleParams, rate
from pyssarv.messages import STALE_S, CarState, Drawing, Odometry, Pose, Telemetry
from pyssarv.odometry import ODOMETRY
from pyssarv.sim import Simulation
from pyssarv.sim.physics import draw_car

READS_GAMEPADS = sys.platform == "linux"  # elsewhere, the browser does
_MIDDLE = Pose(0.0, 0.0, math.pi / 2)  # facing up on the page


class Picture(Module):
    """The car on the page. It stays in the middle and faces up, and the room moves around it.

    Rings around the LiDAR are 1, 2, 5 and 10 m away from it.
    """

    inputs: ClassVar = {"telemetry": Telemetry, "odometry": Odometry, "car_specs": CarSpecs}
    outputs: ClassVar = {"true_state": CarState, "draw_car": Drawing, "draw_rings": Drawing}

    class Params(ModuleParams):
        rate_hz: float = rate(50.0)

    def __init__(self, params: Any = None) -> None:
        super().__init__(params)
        self._rings_at: float | None = None

    def step(self, inputs: Inputs, now: float) -> dict[str, Any]:
        car = inputs["car_specs"] or CarSpecs()
        speed = steering = turning = 0.0
        if inputs.age("telemetry") <= STALE_S:
            speed, steering = inputs["telemetry"].speed, inputs["telemetry"].steering
        if inputs.age("odometry") <= STALE_S:
            turning = inputs["odometry"].yaw_rate
        state = CarState(
            _MIDDLE, speed, 0.0, turning, steering, 0.0, touching=False, contacts=0, laps=0
        )
        out: dict[str, Any] = {"true_state": state, "draw_car": draw_car(state, car)}
        if car.lidar_forward != self._rings_at:
            self._rings_at = car.lidar_forward
            out["draw_rings"] = rings(car.lidar_forward)
        return out


class PretendVesc(Vesc):
    """Drives a pretend VESC, and leaves anything alone that could be a real one."""

    def connect(self) -> Board:
        board = super().connect()
        if board.firmware.hardware != HARDWARE:
            board.close()
            raise LinkError("wrong", f"{board.firmware} may be real, so it is left alone")
        return board


class Car(Simulation):
    """Everything is real, so it drives the same on a stand and on the floor.

    `pretend` holds the addresses of a pretend LiDAR and VESC, to try all this without a car.
    """

    kind = "car"
    real = frozenset({"wheels", "LiDAR"})
    deadman = True

    def __init__(
        self,
        store: ConfigStore | None = None,
        pretend: tuple[str, str] | None = None,
        **options: Any,
    ) -> None:
        self._pretend = pretend
        super().__init__(open_floor(), store=store, **options)
        if pretend:
            lidar, vesc = pretend
            self.runtime.slots["hokuyo"].tune(address=lidar)
            self.runtime.slots["vesc"].tune(port=vesc)
        self.hold()

    def about_run(self) -> dict[str, Any]:
        return super().about_run() | ({"kind": "pretend car"} if self._pretend else {})

    def _add_control(self) -> None:
        if READS_GAMEPADS:
            self.runtime.add("car_gamepad", Gamepad)
        # Its speeds are kept apart from those of the simulator, which are higher.
        self.runtime.add("control", Family.single("car_control", Deadman))

    def _add_car(self, physics: str) -> None:
        self.runtime.add("vesc", PretendVesc if self._pretend else Vesc)
        self.runtime.add("odometry", ODOMETRY, "sensored")
        self.runtime.add("picture", Picture)

    def _add_lidar(self) -> None:
        self.runtime.add("hokuyo", Hokuyo)
