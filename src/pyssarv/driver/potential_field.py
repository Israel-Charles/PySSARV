"""An artificial potential field: walls push, and the way ahead pulls."""

from __future__ import annotations

import math

import numpy as np

from pyssarv.core import param
from pyssarv.driver import DRIVER, View
from pyssarv.driver._direction import DirectionDriver, ahead, ends
from pyssarv.messages import Shape

_ARROW_M = 1.0  # drawn for a force as strong as the pull


@DRIVER.register("potential_field")
class PotentialField(DirectionDriver):
    """Every hit pushes the car away, something ahead pulls it, and it goes where the sum points.

    A hit at half the distance pushes twice as hard.
    """

    class Params(DirectionDriver.Params):
        pull: float = param(
            2.5, min=0.0, max=10.0, step=0.1, unit="1/m",
            help="How hard the way ahead pulls. A long wall 1 m beside the car pushes with 0.8.",
        )  # fmt: skip
        reach: float = param(
            2.0, min=0.2, max=10.0, step=0.1, unit="m", help="Hits farther away do not push."
        )

    def direction(self, now: View) -> tuple[float, list[Shape]]:
        p, car = self.params, now.car
        angles, ranges = ahead(now.scan, p.view, now.scan.max_range)
        push = push_of(angles, ranges, p.reach, now.scan.step)
        pull = np.array([p.pull, 0.0])
        total = push + pull
        # At most to the side, since it does not drive backward.
        toward = math.atan2(total[1], max(total[0], 0.0))
        near = ranges < p.reach
        lidar = np.array([car.lidar_forward, 0.0])
        size = _ARROW_M / max(p.pull, 1.0)
        return toward, [
            Shape("dots", ends(car, angles[near], ranges[near]), "clear", 9.0),
            *(
                Shape("line", np.stack([lidar, lidar + size * force]), color, width)
                for force, color, width in (
                    (pull, "faint", 3.0),
                    (push, "danger", 3.0),
                    (total, "start", 4.0),
                )
            ),
            Shape("mark", (lidar + size * total)[None], "start", 14.0),
        ]


def push_of(angles: np.ndarray, ranges: np.ndarray, reach: float, step: float) -> np.ndarray:
    """The push of all hits together, x forward and y to the left, in 1/m."""
    strength = np.where(ranges < reach, step / np.maximum(ranges, 0.05), 0.0)
    return -np.array([strength @ np.cos(angles), strength @ np.sin(angles)])
