"""The gap follower of blaze_racer.

Ported from its `follow_the_gap` and `autonomy_core` packages, which are under the MIT license:
https://github.com/airacer-ucf/blaze_racer
"""

from __future__ import annotations

import math

import numpy as np

from pyssarv.core import param
from pyssarv.driver import DRIVER, Driver, View
from pyssarv.driver._direction import fan, longest, target
from pyssarv.messages import Drawing, DriveCommand


@DRIVER.register("follow_gap_blaze")
class FollowGapBlaze(Driver):
    """The gap follower of blaze_racer, with its settings and their names.

    It steers half of the way toward the deepest part of the widest gap, and has three speeds. Its
    bubble and its windows are counted in beams, so they depend on the LiDAR.
    """

    class Params(Driver.Params):
        fast_speed: float = param(
            4.0, min=0.0, max=20.0, step=0.1, unit="m/s",
            help="With the wheels nearly straight. It never goes faster than speed.",
        )  # fmt: skip
        straights_speed: float = param(
            2.5, min=0.0, max=20.0, step=0.1, unit="m/s", help="In slight bends."
        )
        corners_speed: float = param(
            1.5, min=0.0, max=20.0, step=0.1, unit="m/s", help="In all other bends."
        )
        fast_steering_angle: float = param(
            0.0698, min=0.0, max=1.0, step=0.001, unit="rad",
            help="Up to this angle of the wheels, it drives at fast speed.",
        )  # fmt: skip
        straights_steering_angle: float = param(
            0.1396, min=0.0, max=1.0, step=0.001, unit="rad",
            help="Up to this one at straights speed, and beyond it at corners speed.",
        )  # fmt: skip
        steering_gain: float = param(
            0.5, min=0.0, max=2.0, step=0.05,
            help="How far it turns the wheels, as a share of the angle to its aim.",
        )  # fmt: skip
        max_steer: float = param(
            0.349066, min=0.05, max=1.0, step=0.01, unit="rad", help="It never steers farther."
        )
        fov_degrees: float = param(
            180.0, min=60.0, max=360.0, step=5.0, unit="deg",
            help="How much of the scan it uses, centered on straight ahead.",
        )  # fmt: skip
        max_lidar_dist: float = param(
            10.0, min=1.0, max=30.0, step=1.0, unit="m",
            help="Whatever is farther away counts as this far.",
        )  # fmt: skip
        preprocess_conv_size: int = param(
            3, min=1, max=50, unit="beams", help="Averages so many neighbors against noise."
        )
        bubble_radius: int = param(
            60, min=0, max=500, unit="beams",
            help="Beams to leave out on each side of the nearest hit.",
        )  # fmt: skip
        best_point_conv_size: int = param(
            200, min=1, max=1000, unit="beams",
            help="It aims where so many neighbors reach farthest on average. In a gap that is "
            "narrower, it aims at the middle.",
        )  # fmt: skip

    def drive(self, now: View) -> tuple[DriveCommand, Drawing]:
        p, scan, car = self.params, now.scan, now.car
        half = math.radians(p.fov_degrees) / 2
        first = max(math.ceil((-half - scan.first_angle) / scan.step), 0)
        end = math.floor((half - scan.first_angle) / scan.step) + 1
        angles = scan.angles[first:end]
        ranges = np.clip(scan.ranges[first:end], 0.0, p.max_lidar_dist)
        ranges = np.minimum(_averages(ranges, p.preprocess_conv_size), p.max_lidar_dist)

        nearest = int(ranges.argmin())
        bubble = slice(
            max(nearest - p.bubble_radius, 0), min(nearest + p.bubble_radius, len(ranges) - 1)
        )
        free = ranges.copy()
        free[bubble] = 0.0
        start, stop = longest(free > 0)
        if start == stop:
            aim = len(free) // 2
        elif stop - start < p.best_point_conv_size:
            aim = start + (stop - start) // 2
        else:
            aim = start + int(_averages(free[start:stop], p.best_point_conv_size).argmax())

        most = min(p.max_steer, car.max_steering)
        angle = max(-most, min(most, p.steering_gain * float(angles[aim])))
        if abs(angle) > p.straights_steering_angle:
            speed = p.corners_speed
        elif abs(angle) > p.fast_steering_angle:
            speed = p.straights_speed
        else:
            speed = p.fast_speed
        shapes = (
            fan(car, angles[start:stop], ranges[start:stop]),
            fan(car, angles[bubble], ranges[bubble], "blocked"),
            *target(car, float(angles[aim]), float(ranges[aim])),
        )
        return DriveCommand(min(speed, p.speed), angle), Drawing(shapes, from_car=True)


def _averages(values: np.ndarray, count: int) -> np.ndarray:
    """The average of each one and its neighbors, `count` in all. Those past the ends count as 0."""
    count = min(count, len(values))
    return np.convolve(values, np.ones(count), "same") / count
