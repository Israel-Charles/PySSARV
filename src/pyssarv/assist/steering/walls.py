"""Steering away from walls."""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from pyssarv.assist import Situation, passed
from pyssarv.assist.arcs import free_distances, lane, room_beside
from pyssarv.assist.steering import STEERING, Steering
from pyssarv.core import param
from pyssarv.messages import Drawing, Shape

_ANGLES = 41
_NEAREST_M = 0.6  # it looks at least this far, also when slow
_WHEELS_S = 0.05  # until the wheels have turned
_NARROWER_M = 0.02  # the most a wall that the car leans on makes it count as narrower
_AWAY = 1.0  # rad per m that the car is too close to a wall
# What it costs to be off the wanted angle, and to change its mind. Per rad, in shares of the way it
# looks ahead.
_OFF, _CHANGE = 0.15, 0.02


@STEERING.register("walls")
class WallSteering(Steering):
    """Picks the free steering angle closest to the driver's.

    It looks along many curves at once. If the one the driver steers for is free, it does
    nothing. If none is free, it takes the one that goes on for longest.
    """

    class Params(Steering.Params):
        distance: float = param(
            0.15, min=0.0, max=1.0, step=0.01, unit="m",
            help="Room to keep between the car and the walls. Higher steers earlier.",
        )  # fmt: skip
        look_ahead: float = param(
            0.5, min=0.1, max=2.0, step=0.05, unit="s",
            help="How far ahead the way must be free, in time. Higher steers earlier and more "
            "smoothly, but leaves the driver less choice.",
        )  # fmt: skip

    def __init__(self, params: Any = None) -> None:
        super().__init__(params)
        self._last = 0.0
        # Compile now rather than during the first step.
        free_distances(np.zeros((1, 2)), np.zeros(1), 0.4, -0.1, 0.1, 0.1)

    def angle(self, now: Situation) -> tuple[float | None, Drawing]:
        p, car = self.params, now.car
        front, rear, half = car.corners()[0, 0], car.corners()[1, 0], car.width / 2
        asked = max(-car.max_steering, min(car.max_steering, now.asked.steering))
        points = passed(now.points, now.motion, _WHEELS_S)
        reach = max(_NEAREST_M, now.motion.speed * p.look_ahead)
        highest = self.widest_angle(now)
        lowest, wanted = -highest, asked
        # Too close to a wall already? Then the way may be narrower, but has to lead away from it.
        gaps = room_beside(points, front, rear, half)
        left, right = (half + max(-_NARROWER_M, min(gap, p.distance)) for gap in gaps)
        keep = min(p.distance, sum(gaps) / 2)  # between two such walls, stay in the middle
        if gaps[0] < keep:
            highest = max(lowest, _AWAY * (gaps[0] - keep))
            wanted = min(asked, highest)
        elif gaps[1] < keep:
            lowest = min(highest, _AWAY * (keep - gaps[1]))
            wanted = max(asked, lowest)
        angles = np.append(np.linspace(lowest, highest, _ANGLES), wanted)
        curves = np.tan(angles) / car.wheelbase
        rooms, touched = free_distances(points, curves, front, rear, left, right)
        blocked = rooms[-1] < reach
        if not blocked and wanted == asked:
            self._last = asked
            return None, self._draw(curves[-1], reach, front, half)
        off, free = np.abs(angles - wanted), rooms >= reach
        if free.any():
            best = int(np.where(free, off, math.inf).argmin())
        else:
            change = np.abs(angles - self._last)
            best = int((rooms / reach - _OFF * off - _CHANGE * change).argmax())
        self._last = float(angles[best])
        shapes = self._draw(curves[best], min(reach, rooms[best]), front, half).shapes
        if blocked:
            middle, hit = lane(curves[-1], front, rooms[-1], 0.0)[:17], now.points[[touched[-1]]]
            shapes += (Shape("line", middle, "danger"), Shape("mark", hit, "danger", 14.0))
        return self._last, Drawing(shapes, from_car=True)

    def _draw(self, curve: float, room: float, front: float, half: float) -> Drawing:
        return Drawing((Shape("area", lane(curve, front, room, half), "clear"),), from_car=True)
