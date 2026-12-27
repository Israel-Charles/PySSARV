"""Braking by the time to a crash, one LiDAR beam at a time."""

from __future__ import annotations

import math

import numpy as np

from pyssarv.assist.arcs import lane
from pyssarv.assist.braking import BRAKING, Braking
from pyssarv.car_specs import CarSpecs
from pyssarv.core import param
from pyssarv.messages import Advice, Drawing, DriveCommand, Odometry, Shape


@BRAKING.register("ittc")
class IttcBraking(Braking):
    """Brakes when a wall comes too close in time, as if the car went straight on.

    The angle of a beam says two things about the point it hits. The sine tells how far beside
    the car the point passes, and one that passes far enough does not count. The cosine tells how
    fast the car comes closer to it. That speed decides both how long it takes until the car is
    there, and how long the car needs to stop.

    It ignores steering, so it also brakes in a bend for the wall straight ahead.
    """

    class Params(Braking.Params):
        side_margin: float = param(
            0.1, min=0.0, max=2.0, step=0.01, unit="m",
            help="Walls that pass farther beside the car than this do not count. "
            "Lower brakes less often, higher misses less.",
        )  # fmt: skip
        brake_below: float = param(
            0.0, min=0.0, max=3.0, step=0.05, unit="s",
            help="Time to a crash at which it brakes, whatever the speed. "
            "0 works out the time the car needs to stop.",
        )  # fmt: skip

    def advise(
        self, points: np.ndarray, motion: Odometry, asked: DriveCommand, car: CarSpecs
    ) -> tuple[Advice, Drawing]:
        p = self.params
        front, half = car.corners()[0, 0], car.width / 2
        x, y = points[:, 0] - car.lidar_forward, points[:, 1]
        bumper, side = front - car.lidar_forward, half + p.side_margin
        in_the_way = (x > bumper) & (np.abs(y) < side)
        x, y = x[in_the_way], y[in_the_way]
        room, fastest, braking, shapes = math.inf, math.inf, False, []
        if x.size:
            ranges = np.hypot(x, y)
            closing = x / ranges  # the cosine: the share of the car's speed along each beam
            # Each beam leaves the car at its front or at its side. The margin counts as car.
            ends = bumper + (0.0 if p.brake_below else p.margin)
            over_car = ranges * np.minimum(ends / x, half / np.maximum(np.abs(y), 1e-9))
            left = np.maximum(ranges - over_car, 0.0)
            if p.brake_below:
                allowed = left / p.brake_below
            else:
                allowed = self.safe_speed(left, motion.speed * closing, car)
            limits = allowed / closing
            first = int(limits.argmin())
            room, fastest = float(x[first]) - bumper, float(limits[first])
            hit = np.array([car.lidar_forward + x[first], y[first]])
            braking = self.brakes(fastest, motion, asked)
            color = "danger" if braking else "faint"
            shapes = [Shape("line", np.array([[car.lidar_forward, 0.0], hit]), color, 2.0)]
            if braking:
                shapes.append(Shape("mark", hit[None], color, 14.0))
        reach = min(room, self.stopping_distance(motion.speed, car))
        way = Shape("area", lane(0.0, front, reach, side), "blocked" if braking else "clear")
        return self.limit(fastest, motion, asked), Drawing((way, *shapes), from_car=True)
