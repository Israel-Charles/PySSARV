"""Steering back to a line on the map."""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from pyssarv.assist import Situation
from pyssarv.assist.steering import STEERING, Steering
from pyssarv.core import param
from pyssarv.maps import Track
from pyssarv.messages import Advice, Drawing, Pose, Shape

_SPACING_M = 0.05
_NEAREST_M = 0.6  # it aims at least this far ahead, also when slow
_SHOWN_M = 3.0


@STEERING.register("line")
class LineSteering(Steering):
    """Steers back when the car leaves a line that comes with the map.

    It works out how far beside the line the driver's steering leads. If that is too far, it aims
    at a point ahead, as in pure pursuit. The line is the middle of the track for now.
    """

    class Params(Steering.Params):
        distance: float = param(
            0.2, min=0.0, max=2.0, step=0.01, unit="m",
            help="How far from the line the driver may go. At 0, it follows the line by itself.",
        )  # fmt: skip
        look_ahead: float = param(
            0.35, min=0.1, max=2.0, step=0.05, unit="s",
            help="How far ahead it aims, in time. Higher is smoother, but cuts corners.",
        )  # fmt: skip

    def __init__(self, params: Any = None) -> None:
        super().__init__(params)
        self._track: Track | None = None
        self._line: np.ndarray | None = None

    def advise(self, now: Situation) -> tuple[Advice, Drawing]:
        if now.track is not self._track:
            self._track, self._line = now.track, None
            if now.track is not None and now.track.centerline is not None:
                self._line = _evenly_spaced(now.track.centerline[:, :2])
        if self._line is None:
            return Advice(unable="this map has no line"), Drawing()
        if now.pose is None:
            return Advice(unable="the car does not know where it is"), Drawing()
        return super().advise(now)

    def angle(self, now: Situation) -> tuple[float | None, Drawing]:
        line, pose, car = self._line, now.pose, now.car
        reach = max(_NEAREST_M, now.motion.speed * self.params.look_ahead)
        here = np.array(pose[:2])
        nearest = int(np.hypot(*(line - here).T).argmin())
        facing = np.array([math.cos(pose.heading), math.sin(pose.heading)])
        along = np.roll(line, -1, axis=0) - np.roll(line, 1, axis=0)
        way = 1 if along[nearest] @ facing >= 0 else -1  # either way around the track
        ahead = nearest + way * np.arange(round(max(_SHOWN_M, 2 * reach) / _SPACING_M))
        line, along = line[ahead % len(line)], way * along[ahead % len(line)]
        left = np.stack([-along[:, 1], along[:, 0]], axis=1)
        left /= np.hypot(*left.T)[:, None]

        asked = max(-car.max_steering, min(car.max_steering, now.asked.steering))
        there = pose.to_map(_after(math.tan(asked) / car.wheelbase, reach))[0]
        closest = int(np.hypot(*(line - there).T).argmin())
        beside = float((there - line[closest]) @ left[closest])
        shown = Shape("line", line[: round(_SHOWN_M / _SPACING_M)], "clear", 5.0)
        allowed = self.params.distance
        if abs(beside) <= allowed:
            return None, Drawing((shown,))

        aim = round(reach / _SPACING_M)
        target = line[aim] + math.copysign(allowed, beside) * left[aim]
        x, y = _from_car(pose, target)
        most = self.widest_angle(now)
        angle = math.atan(2 * car.wheelbase * y / (x * x + y * y))
        return max(-most, min(most, angle)), Drawing(
            (shown, Shape("line", np.stack([here, target]), "danger", 2.0),
             Shape("mark", target[None], "danger", 14.0))
        )  # fmt: skip


def _after(curve: float, distance: float) -> np.ndarray:
    """Where a car that starts at the origin is after driving along a curve."""
    turned = curve * distance
    if abs(turned) < 1e-6:
        return np.array([[distance, 0.0]])
    return np.array([[math.sin(turned) / curve, (1 - math.cos(turned)) / curve]])


def _from_car(pose: Pose, point: np.ndarray) -> tuple[float, float]:
    c, s = math.cos(pose.heading), math.sin(pose.heading)
    x, y = point - np.array(pose[:2])
    return c * x + s * y, c * y - s * x


def _evenly_spaced(line: np.ndarray) -> np.ndarray:
    """The same closed line, with a point every few centimeters."""
    closed = np.concatenate([line, line[:1]])
    at = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(closed, axis=0).T))])
    even = np.linspace(0.0, at[-1], max(round(at[-1] / _SPACING_M), 8), endpoint=False)
    return np.stack([np.interp(even, at, closed[:, i]) for i in (0, 1)], axis=1)
