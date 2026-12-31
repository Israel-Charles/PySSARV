"""What a real LiDAR sees, on the page. The car stands still, and its motor is left alone."""

from __future__ import annotations

import dataclasses
from typing import Any, ClassVar

import numpy as np

from pyssarv.car.hokuyo import Hokuyo
from pyssarv.car_specs import CarSpecs
from pyssarv.core import Inputs
from pyssarv.maps import Track
from pyssarv.messages import Drawing, DriveCommand, Pose, Shape
from pyssarv.sim import Simulation
from pyssarv.sim.physics import Motion, WallParams
from pyssarv.sim.physics.kinematic import Kinematic

RINGS_M = (1.0, 2.0, 5.0, 10.0)
_FAR_M = 30.0  # as far as the LiDAR sees


class Parked(Kinematic):
    """The car stays where it is. Its front wheels show where it would steer.

    Rings around the LiDAR are 1, 2, 5 and 10 m away from it.
    """

    outputs: ClassVar = {**Kinematic.outputs, "draw_rings": Drawing}
    Params = WallParams

    def __init__(self, params: Any = None) -> None:
        super().__init__(params)
        self._rings_at: float | None = None

    def wanted(self, inputs: Inputs) -> DriveCommand:
        return dataclasses.replace(super().wanted(inputs), speed=0.0)

    def accelerate(self, speed: float, motion: Motion, car: CarSpecs, dt: float) -> float:
        return 0.0

    def step(self, inputs: Inputs, now: float) -> dict[str, Any] | None:
        out = super().step(inputs, now)
        forward = (inputs["car_specs"] or CarSpecs()).lidar_forward
        if out and forward != self._rings_at:
            self._rings_at = forward
            out["draw_rings"] = rings(forward)
        return out


class Look(Simulation):
    """A parked car with a real LiDAR, on an open floor unless it is given a map."""

    kind = "look"
    real = frozenset({"LiDAR"})

    def __init__(self, track: Track | None = None, **options: Any) -> None:
        super().__init__(track or open_floor(), **options)

    def _add_car(self, physics: str) -> None:
        self.runtime.add("physics", Parked)

    def _add_lidar(self) -> None:
        self.runtime.add("hokuyo", Hokuyo)


def open_floor() -> Track:
    """A floor without walls. The car is in its middle, and faces up on the page."""
    cells = round(2 * _FAR_M / 0.1)
    under_the_car = ((-0.01, 0.0), (0.01, 0.0))
    return Track(
        "open floor", np.ones((cells, cells), dtype=bool), 0.1, Pose(-_FAR_M, -_FAR_M, 0.0),
        start_line=under_the_car,
    )  # fmt: skip


def rings(forward: float) -> Drawing:
    """How far things are from a LiDAR this far in front of the rear axle."""
    around = np.linspace(0.0, 2 * np.pi, 91)
    circle = np.stack([np.cos(around), np.sin(around)], axis=1)
    middle = np.array([forward, 0.0])
    shapes = (Shape("line", middle + radius * circle, "faint", 1.0) for radius in RINGS_M)
    return Drawing(tuple(shapes), from_car=True)
