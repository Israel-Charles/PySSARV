"""Drivers: algorithms that drive by themselves. Each file in this folder adds one.

A driver writes the command it wants. `control` passes it on when no person drives, and the
assists help it as they help a person.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, ClassVar, Literal

import numpy as np

from pyssarv.assist import hits
from pyssarv.car_specs import CarSpecs
from pyssarv.core import Family, Inputs, Module, ModuleParams, param, rate
from pyssarv.messages import STALE_S, Drawing, DriveCommand, Odometry, Scan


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


DRIVER = Family("driver", Driver, package=__name__)
