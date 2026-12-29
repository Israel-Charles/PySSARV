"""Counts how often the car goes around."""

from __future__ import annotations

import numpy as np

from pyssarv.car_specs import CarSpecs
from pyssarv.maps import Track
from pyssarv.messages import Pose
from pyssarv.sim.raycast import cast

_LONGEST_LINE_M = 20.0


def room_beside(track: Track, pose: Pose) -> tuple[float, float]:
    """Meters from a place to the wall on its left and on its right."""
    sides = pose.heading + np.array([np.pi / 2, -np.pi / 2])
    left, right = cast(track, pose, sides, _LONGEST_LINE_M)
    return float(left), float(right)


class LapCounter:
    """Counts full laps, either way around.

    The line goes from wall to wall at the track's start. The middle of the front bumper has to
    cross it twice in the same direction, so going back and forth over it counts nothing. A car
    that is put down on the line starts its first lap there.
    """

    def __init__(self) -> None:
        self.count = 0
        self._start: Pose | None = None
        self._left = self._right = 0.0
        self._last = 0  # the direction of the latest crossing: 1, -1, or 0 before the first

    def begin(self, track: Track, pose: Pose, car: CarSpecs) -> None:
        """Count from zero, for a car that was just put down."""
        self.count = 0
        self._start = track.start
        self._left, self._right = room_beside(track, track.start)
        front, rear = _bumpers(car)
        self._last = self._crossed(pose.to_map(np.array([rear, front])))

    def move(self, before: Pose, after: Pose, car: CarSpecs) -> None:
        front, _ = _bumpers(car)
        way = self._crossed(np.array([before.to_map(front), after.to_map(front)]))
        if way:
            self.count += way == self._last
            self._last = way

    def _crossed(self, path: np.ndarray) -> int:
        """1 if the path from one point to another crosses the line forward, -1 if backward."""
        if self._start is None:
            return 0
        (x0, y0), (x1, y1) = self._start.from_map(path)
        if (x0 < 0) == (x1 < 0):
            return 0
        y = y0 + (y1 - y0) * x0 / (x0 - x1)
        if not -self._right <= y <= self._left:
            return 0  # on another part of the track
        return 1 if x1 >= 0 else -1


def _bumpers(car: CarSpecs) -> tuple[tuple[float, float], tuple[float, float]]:
    """The middle of the front and of the rear bumper, from the rear axle."""
    corners = car.corners()
    return (float(corners[0, 0]), 0.0), (float(corners[1, 0]), 0.0)
