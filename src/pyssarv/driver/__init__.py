"""Drivers: algorithms that drive by themselves. Each file in this folder adds one.

A driver writes the command it wants. `control` passes it on when no person drives, and the
assists help it as they help a person.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, ClassVar, Literal

import numpy as np

from pyssarv.assist import hits
from pyssarv.car_specs import CarSpecs
from pyssarv.core import Family, Inputs, Module, ModuleParams, param, rate
from pyssarv.messages import STALE_S, Drawing, DriveCommand, Odometry, Scan

_BRAKING = 4.0  # m/s^2
_STOPS_M = 0.4  # from the LiDAR to a wall ahead
_CREEP = 0.3  # m/s, so that recovery knows that it still wants to go on


@dataclass(frozen=True, eq=False)
class View:
    """What a driver knows when it decides."""

    scan: Scan
    points: np.ndarray  # its hits from right to left, one per row, seen from the rear axle now
    motion: Odometry
    car: CarSpecs
    now: float


class Driver(Module):
    """The parts every driver shares. It reads only what a real car can know.

    A driver provides `drive`.
    """

    inputs: ClassVar = {"car_specs": CarSpecs, "scan": Scan, "odometry": Odometry}
    outputs: ClassVar = {"driver": DriveCommand, "draw_driver": Drawing}

    class Params(ModuleParams):
        rate_hz: float = rate(40.0)
        mode: Literal["off", "show", "on"] = param(
            "off", shared=True, help="Show draws what it sees, but leaves the car alone."
        )
        speed: float = param(
            2.0, min=0.0, max=20.0, step=0.1, unit="m/s", shared=True,
            help="How fast it goes where nothing slows it down.",
        )  # fmt: skip

    def drive(self, now: View) -> tuple[DriveCommand, Drawing]:
        """What the car should do now, and what to draw."""
        raise NotImplementedError

    def step(self, inputs: Inputs, now: float) -> dict[str, Any]:
        known = all(inputs.age(name) <= STALE_S for name in ("scan", "odometry"))
        if self.params.mode == "off" or not known:
            return {"draw_driver": Drawing()}
        car, scan, motion = inputs["car_specs"] or CarSpecs(), inputs["scan"], inputs["odometry"]
        points = hits(scan, car, motion, inputs.age("scan"))
        command, drawing = self.drive(View(scan, points, motion, car, now))
        if self.params.mode == "show":
            return {"draw_driver": drawing}
        return {"driver": command, "draw_driver": drawing}


class CarefulDriver(Driver):
    """A driver that can slow down for bends, and for walls ahead."""

    class Params(Driver.Params):
        slow_in_bends: bool = param(
            True, shared=True, help="It slows down where the tires could not hold it."
        )
        cornering: float = param(
            6.0, min=1.0, max=20.0, step=0.5, unit="m/s^2", shared=True,
            help="How hard it may corner. It slows down for bends that need more.",
        )  # fmt: skip
        slow_at_walls: bool = param(
            True, shared=True, help="It slows down so that it can stop before a wall ahead."
        )

    def speed(self, angle: float, now: View) -> float:
        """How fast to go with the wheels at this angle."""
        p, limits = self.params, [self.params.speed]
        if p.slow_in_bends:
            curve = abs(math.tan(angle)) / now.car.wheelbase
            limits.append(math.sqrt(p.cornering / max(curve, 1e-6)))
        if p.slow_at_walls:
            to_stop = math.sqrt(2 * _BRAKING * max(straight_ahead(now) - _STOPS_M, 0.0))
            limits.append(max(to_stop, _CREEP))
        return min(limits)


def straight_ahead(now: View) -> float:
    """How far from the LiDAR the first thing is that the car would hit going straight."""
    x, y = now.points.T
    in_the_way = (np.abs(y) < now.car.width / 2) & (x > now.car.lidar_forward)
    return float(x[in_the_way].min(initial=np.inf)) - now.car.lidar_forward


DRIVER = Family("driver", Driver, package=__name__)
