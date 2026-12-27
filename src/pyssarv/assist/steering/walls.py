"""Steering away from walls."""

from __future__ import annotations

import math
from typing import Any, NamedTuple

import numpy as np

from pyssarv.assist import Situation, passed
from pyssarv.assist.arcs import NOISE_M, along, free_distances, lane, room_beside
from pyssarv.assist.steering import STEERING, Steering
from pyssarv.core import param
from pyssarv.messages import Drawing, Pose, Shape

_ANGLES, _THEN = 21, 11  # tried for the first move, and for what comes after each
_FIRST_S, _FIRST_M = 0.15, 0.2  # how long the first move is, at least so many meters
_NEAREST_M = 0.6  # it looks at least this far beyond that
_TIGHT_M = 0.05  # kept from walls where there is no room for more
_WHEELS_S = 0.05  # until the wheels have turned
_BEAMS = 3  # every third is enough
_NARROWER_M = 0.02  # the most a wall that the car leans on makes it count as narrower
_AWAY = 1.0  # rad per m that the car is too close to a wall
# What it costs to be off the driver's angle, and to change its mind. Per rad, in shares of the way.
_OFF, _CHANGE = 0.15, 0.02


class _Way(NamedTuple):
    """Steering at one angle for a moment, and then at the best one from there."""

    angle: float
    room: float  # how far the car gets
    curve: float  # of the second part


@STEERING.register("walls")
class WallSteering(Steering):
    """Turns the wheels when the driver's way leads to where there is no way out.

    It lets the driver go on for a moment, and looks whether any steering angle is free from
    there. If not, it takes the closest angle to the driver's that leaves a way out.
    """

    class Params(Steering.Params):
        distance: float = param(
            0.15, min=0.0, max=1.0, step=0.01, unit="m",
            help="Room to keep between the car and the walls, where there is enough. Higher "
            "steers earlier.",
        )  # fmt: skip
        look_ahead: float = param(
            0.5, min=0.1, max=2.0, step=0.05, unit="s",
            help="How far the way out must be free, in time. Higher steers earlier and more "
            "smoothly, but leaves the driver less choice.",
        )  # fmt: skip

    def __init__(self, params: Any = None) -> None:
        super().__init__(params)
        self._last = 0.0
        # Compile now rather than during the first step.
        free_distances(np.zeros((1, 2)), np.zeros(1), 0.4, -0.1, 0.1, 0.1)

    def angle(self, now: Situation) -> tuple[float | None, Drawing]:
        car, speed = now.car, now.motion.speed
        asked = max(-car.max_steering, min(car.max_steering, now.asked.steering))
        first = max(_FIRST_M, speed * _FIRST_S)
        whole = first + max(_NEAREST_M, speed * self.params.look_ahead)
        points = passed(now.points[::_BEAMS], now.motion, _WHEELS_S)
        points = points[np.hypot(*points.T) < whole + car.length]
        front, rear, half = car.corners()[0, 0], car.corners()[1, 0], car.width / 2
        gaps = room_beside(points, front, rear, half)
        widest = self.widest_angle(now)
        then = np.tan(np.linspace(-widest, widest, _THEN)) / car.wheelbase

        def look(angle: float, distance: float) -> _Way:
            # Closer to a wall already? Then it may stay that close, but come no closer. When it
            # steers away, its tail swings out a little.
            toward = (NOISE_M if angle >= 0 else 0.0, NOISE_M if angle <= 0 else 0.0)
            sides = (
                half + max(-_NARROWER_M, min(gap + more, distance))
                for gap, more in zip(gaps, toward, strict=True)
            )
            body, curve = (front, rear, *sides), math.tan(angle) / car.wheelbase
            room = free_distances(points, np.array([curve]), *body)[0][0]
            if room < first:
                return _Way(angle, room, curve)
            curves = np.append(then, curve)
            rooms = free_distances(along(curve, first).from_map(points), curves, *body)[0]
            best = int(rooms.argmax())
            return _Way(angle, min(first + rooms[best], whole), curves[best])

        # Nothing free with the whole distance? Then with less.
        for distance in (self.params.distance, min(self.params.distance, _TIGHT_M)):
            way = look(asked, distance)
            if way.room >= whole:
                self._last = asked
                return None, _draw(way, first, now)
            ways = []
            angles = _angles_away(gaps, widest, distance)
            for angle in angles[np.abs(angles - asked).argsort()]:
                ways.append(look(float(angle), distance))
                if ways[-1].room >= whole:
                    break
            else:
                continue
            best = ways[-1]
            break
        else:
            best = max(ways, key=lambda way: way.room / whole - _OFF * abs(way.angle - asked)
                       - _CHANGE * abs(way.angle - self._last))  # fmt: skip
        self._last = best.angle
        return best.angle, _draw(best, first, now, asked)


def _angles_away(gaps: tuple[float, float], widest: float, distance: float) -> np.ndarray:
    """The angles to choose from. Next to a wall that is too close, only those that lead away."""
    left, right = gaps
    keep = min(distance, (left + right) / 2)  # between two such walls, stay in the middle
    lowest, highest = -widest, widest
    if left < keep:
        highest = max(-widest, _AWAY * (left - keep))
    elif right < keep:
        lowest = min(widest, _AWAY * (keep - right))
    return np.linspace(lowest, highest, _ANGLES)


def _draw(way: _Way, first: float, now: Situation, asked: float | None = None) -> Drawing:
    """The way it takes, and where the driver's angle would end."""
    car, front, half = now.car, now.car.corners()[0, 0], now.car.width / 2
    curve, there = math.tan(way.angle) / car.wheelbase, Pose(0.0, 0.0, 0.0)
    shapes = []
    for part, length in ((curve, min(first, way.room)), (way.curve, way.room - first)):
        if length > 0:
            area = there.to_map(lane(part, front, length, half))
            shapes.append(Shape("area", area, "clear"))
            there = along(part, length)
    if asked is not None:
        curve = math.tan(asked) / car.wheelbase
        (room,), (hit,) = free_distances(
            now.points, np.array([curve]), front, car.corners()[1, 0], half, half
        )
        if math.isfinite(room):
            shapes += (Shape("line", lane(curve, front, room, 0.0)[:17], "danger"),
                       Shape("mark", now.points[[hit]], "danger", 14.0))  # fmt: skip
    return Drawing(tuple(shapes), from_car=True)
