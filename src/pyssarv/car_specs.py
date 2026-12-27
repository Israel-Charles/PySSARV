"""The car's size and limits, shared by everything that needs them."""

from __future__ import annotations

import functools
from typing import Any, ClassVar

import numpy as np

from pyssarv.core import Inputs, Module, ModuleParams, param, rate


class CarSpecs(ModuleParams):
    """Measured on the car. Lengths along the car start at the rear axle."""

    rate_hz: float = rate(10.0)
    length: float = param(0.55, min=0.2, max=1.5, step=0.01, unit="m", help="Bumper to bumper.")
    width: float = param(0.30, min=0.1, max=1.0, step=0.01, unit="m", help="Tire to tire.")
    wheelbase: float = param(0.33, min=0.1, max=1.0, step=0.01, unit="m", help="Axle to axle.")
    lidar_forward: float = param(
        0.27, min=-0.5, max=1.0, step=0.01, unit="m", help="LiDAR ahead of the rear axle."
    )
    max_steering: float = param(
        0.42, min=0.05, max=1.0, step=0.01, unit="rad", help="Largest front wheel angle."
    )
    steering_speed: float = param(
        3.2, min=0.1, max=20.0, step=0.1, unit="rad/s", help="How fast the front wheels turn."
    )
    max_speed: float = param(8.0, min=0.5, max=20.0, step=0.5, unit="m/s", help="Top speed.")
    max_acceleration: float = param(
        5.0, min=0.5, max=20.0, step=0.5, unit="m/s^2", help="When speeding up."
    )
    max_braking: float = param(
        8.0, min=0.5, max=20.0, step=0.5, unit="m/s^2", help="When slowing down."
    )

    def corners(self) -> np.ndarray:
        """The car's corners from its rear axle: front left, rear left, rear right, front right."""
        overhang = (self.length - self.wheelbase) / 2
        front, rear, side = self.wheelbase + overhang, -overhang, self.width / 2
        return np.array([(front, side), (rear, side), (rear, -side), (front, -side)])

    def outline(self, spacing: float) -> np.ndarray:
        """Points around the car, at most `spacing` apart."""
        return _outline(self, spacing)


@functools.lru_cache(maxsize=16)
def _outline(car: CarSpecs, spacing: float) -> np.ndarray:
    corners = car.corners()
    sides = []
    for corner, following in zip(corners, np.roll(corners, -1, axis=0), strict=True):
        count = int(np.ceil(np.linalg.norm(following - corner) / spacing))
        share = np.arange(count)[:, None] / count
        sides.append(corner + share * (following - corner))
    outline = np.concatenate(sides)
    outline.setflags(write=False)
    return outline


class CarSpecsModule(Module):
    """Tells the other modules the car's size and limits."""

    outputs: ClassVar = {"car_specs": CarSpecs}
    Params = CarSpecs

    def step(self, inputs: Inputs, now: float) -> dict[str, Any]:
        return {"car_specs": self.params}
