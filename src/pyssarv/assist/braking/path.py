"""Braking by the room along the way the car is about to go."""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from pyssarv.assist.arcs import free_distances, lane
from pyssarv.assist.braking import BRAKING, Braking
from pyssarv.car_specs import CarSpecs
from pyssarv.core import param
from pyssarv.messages import Advice, Drawing, DriveCommand, Odometry, Shape

_CURVES = 5
_TURNING_KNOWN_ABOVE = 0.5  # m/s: slower, the measured turning says little about the curve
_CREEP = 0.5  # m/s, allowed along a wall that is closer than the side margin
_NARROWER_M = 0.03  # the most a wall that the car leans on makes it count as narrower


@BRAKING.register("path")
class PathBraking(Braking):
    """Brakes when the car could not stop before its body touches a wall along its curve.

    It looks along the curve the driver steers for, the one the car is on now, and some in
    between, since tires that slide do not go where the wheels point.
    """

    class Params(Braking.Params):
        side_margin: float = param(
            0.05, min=0.0, max=0.5, step=0.01, unit="m",
            help="Room to leave beside the car. Higher slows down more between close walls.",
        )  # fmt: skip

    def __init__(self, params: Any = None) -> None:
        super().__init__(params)
        # Compile now rather than during the first step.
        free_distances(np.zeros((1, 2)), np.zeros(1), 0.4, -0.1, 0.1, 0.1)

    def advise(
        self, points: np.ndarray, motion: Odometry, asked: DriveCommand, car: CarSpecs
    ) -> tuple[Advice, Drawing]:
        front, rear, half = car.corners()[0, 0], car.corners()[1, 0], car.width / 2
        steering = max(-car.max_steering, min(car.max_steering, asked.steering))
        curve = math.tan(steering) / car.wheelbase
        turning = motion.speed > _TURNING_KNOWN_ABOVE
        curves = np.linspace(motion.yaw_rate / motion.speed if turning else curve, curve, _CURVES)

        def look(left: float, right: float) -> tuple[float, int, int]:
            rooms, touched = free_distances(points, curves, front, rear, half + left, half + right)
            least = int(rooms.argmin())
            return float(rooms[least]), least, int(touched[least])

        side = self.params.side_margin
        room, least, touched = look(side, side)
        fastest = float(self.safe_speed(room - self.params.margin, motion.speed, car))
        left, right = _gaps(points, front, rear, half)
        if min(left, right) < side and fastest < _CREEP:
            # Already too close to a wall beside it. Let the car leave it, but slowly.
            left, right = (max(-_NARROWER_M, min(gap, side)) for gap in (left, right))
            closer = look(left, right)[0] - self.params.margin
            fastest = max(fastest, min(_CREEP, float(self.safe_speed(closer, motion.speed, car))))
        braking = self.brakes(fastest, motion, asked)
        reach = min(room, self.stopping_distance(motion.speed, car))
        shapes = [Shape("area", lane(curves[least], front, reach, half),
                        "blocked" if braking else "clear")]  # fmt: skip
        if braking and touched >= 0:
            shapes.append(Shape("mark", points[[touched]], "danger", 14.0))
        return self.limit(fastest, motion, asked), Drawing(tuple(shapes), from_car=True)


def _gaps(points: np.ndarray, front: float, rear: float, half: float) -> tuple[float, float]:
    """The room beside the car on the left and on the right, less the noise of the LiDAR."""
    y = points[(points[:, 0] > rear) & (points[:, 0] < front), 1]
    left, right = y[y > 0].min(initial=math.inf), -y[y <= 0].max(initial=-math.inf)
    return float(left) - half - 0.01, float(right) - half - 0.01
