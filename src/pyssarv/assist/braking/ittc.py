"""Braking by the time to a crash, one LiDAR beam at a time."""

from __future__ import annotations

import numpy as np

from pyssarv.assist.braking import BRAKING, Braking
from pyssarv.car_specs import CarSpecs
from pyssarv.core import param
from pyssarv.messages import Advice, Drawing, DriveCommand, Odometry, Shape


@BRAKING.register("ittc")
class IttcBraking(Braking):
    """Brakes when a wall comes too close in time, as if the car went straight on.

    For each beam, the time to collision is the distance from the car's edge, divided by how fast
    that distance shrinks. It ignores steering, so it also brakes for walls the car passes by.
    """

    class Params(Braking.Params):
        brake_below: float = param(
            0.0, min=0.0, max=3.0, step=0.05, unit="s",
            help="Time to a crash at which it brakes. 0 takes the time the car needs to stop.",
        )  # fmt: skip

    def advise(
        self, points: np.ndarray, motion: Odometry, asked: DriveCommand, car: CarSpecs
    ) -> tuple[Advice, Drawing]:
        lidar = np.array([car.lidar_forward, 0.0])
        x, y = (points - lidar).T
        ahead = x > 0.0
        x, y = x[ahead], y[ahead]
        if not x.size:
            return Advice(), Drawing()
        ranges = np.hypot(x, y)
        # How much of each beam is still over the car itself, which ends at its front or its side.
        inside = np.minimum(
            (car.corners()[0, 0] - car.lidar_forward) / x,
            car.width / 2 / np.maximum(np.abs(y), 1e-9),
        )
        # Driving straight on at speed v, beam i shrinks by v * x / range. So the time to a
        # crash is this distance divided by v.
        distances = np.maximum(ranges * (1.0 - inside), 0.0) * ranges / x
        nearest = int(distances.argmin())
        room, below = float(distances[nearest]), self.params.brake_below
        fastest = room / below if below else self.safe_speed(room, motion.speed, car)
        acting = asked.speed > fastest
        hit = lidar + np.array([x[nearest], y[nearest]])
        color = "danger" if acting else "faint"
        shapes = [Shape("line", np.stack([lidar, hit]), color, 2.0)]
        if acting:
            shapes.append(Shape("mark", hit[None], color, 14.0))
        return Advice(acting, fastest=fastest), Drawing(tuple(shapes), from_car=True)
