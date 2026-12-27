"""What the car has driven past, since a LiDAR at the front does not see what is behind."""

from __future__ import annotations

import math
from collections import deque
from typing import NamedTuple

import numpy as np

from pyssarv.assist import Situation
from pyssarv.car_specs import CarSpecs
from pyssarv.maps import Track
from pyssarv.messages import Pose, wrap

_EVERY_M = 0.1  # driven between two scans it keeps
_EVERY_RAD = 0.2  # or turned
_SCANS = 25
_BEAMS = 3  # it keeps every third hit
_WAY_M = 6.0  # how much of the way it keeps
_LOST_S = 0.25  # without being asked
_MOVED_M = 0.3  # more than the wheels say


class _Step(NamedTuple):
    driven: float
    steering: float
    x: float
    y: float


class Memory:
    """Scans and steering of the last few meters.

    It adds up the car's own motion to know where it was. That drifts, but not much over a few
    meters. Places are given from where the car was when the memory began.
    """

    def __init__(self) -> None:
        self._track: Track | None = None
        self._last = -math.inf
        self._forget(None)

    def update(self, now: Situation) -> None:
        """Take in what the car sees and does now. Call this at every step."""
        lost = now.now - self._last > _LOST_S or now.track is not self._track
        if lost or self._was_carried(now.pose):
            self._forget(now.pose)
        else:
            self._drive(now)
        self._track, self._last = now.track, now.now
        x, y, heading = self.place
        old = self._scans[-1][0] if self._scans else None
        if (
            old is None
            or math.hypot(x - old.x, y - old.y) > _EVERY_M
            or abs(wrap(heading - old.heading)) > _EVERY_RAD
        ):
            self._scans.append((self.place, self.place.to_map(now.points[::_BEAMS])))
            self._walls = None

    def hidden(self, now: Situation, within: float) -> np.ndarray:
        """What the LiDAR saw before but does not see now, up to this far from the rear axle."""
        if self._walls is None:
            self._walls = self._remembered(now.car)
        walls, lidar = self.place.from_map(self._walls), (now.car.lidar_forward, 0.0)
        walls = walls[np.hypot(*walls.T) < within]
        view, angles = (np.arctan2(*(some - lidar).T[::-1]) for some in (now.points, walls))
        return walls[(angles > view.max(initial=0.0)) | (angles < view.min(initial=0.0))]

    def _remembered(self, car: CarSpecs) -> np.ndarray:
        walls = np.concatenate([points for _, points in self._scans])
        cells = np.round(walls / 0.02).astype(int) @ (1, 1 << 20)
        walls = walls[np.unique(cells, return_index=True)[1]]  # one per 2 cm
        # There is no wall where the car has been. Its memory can be a few centimeters off.
        corners = car.corners()
        low, high = corners.min(axis=0), corners.max(axis=0)
        for place, _ in self._scans:
            there = place.from_map(walls)
            walls = walls[np.any((there < low) | (there > high), axis=1)]
        return walls

    def knows(self, back: float) -> bool:
        """Whether the car has driven over the ground behind it, this far back."""
        return bool(self._way) and self._way[0].driven <= self.driven - back

    def steering(self, back: float = 0.0) -> float:
        """How the wheels were turned here on the way, on average over the last `back` meters."""
        angles = [step.steering for step in self._way if step.driven >= self.driven - back]
        return sum(angles) / len(angles) if angles else self._way[-1].steering if self._way else 0.0

    def way(self, back: float) -> np.ndarray:
        """Where the car has been, except on the last `back` meters, seen from the car now."""
        there = [(step.x, step.y) for step in self._way if step.driven < self.driven - back]
        return self.place.from_map(np.array(there).reshape(-1, 2))

    def _forget(self, pose: Pose | None) -> None:
        self.place = Pose(0.0, 0.0, 0.0)
        self.driven = 0.0  # forward less backward, m
        self._pose = pose
        self._scans: deque[tuple[Pose, np.ndarray]] = deque(maxlen=_SCANS)
        self._walls: np.ndarray | None = None
        self._way: deque[_Step] = deque()

    def _drive(self, now: Situation) -> None:
        elapsed = now.now - self._last
        gone, turned = now.motion.speed * elapsed, now.motion.yaw_rate * elapsed
        x, y, heading = self.place
        middle = heading + turned / 2
        self.place = Pose(
            x + gone * math.cos(middle), y + gone * math.sin(middle), wrap(heading + turned)
        )
        self.driven += gone
        # A way that is driven back is no longer behind the car.
        while self._way and self._way[-1].driven > self.driven:
            self._way.pop()
        if gone > 0 and (not self._way or self.driven - self._way[-1].driven > 0.02):
            self._way.append(_Step(self.driven, now.steering, self.place.x, self.place.y))
        while self._way and self._way[0].driven < self.driven - _WAY_M:
            self._way.popleft()

    def _was_carried(self, pose: Pose | None) -> bool:
        """Whether the car is somewhere else than its wheels took it."""
        before, self._pose = self._pose, pose
        if pose is None or before is None:
            return False
        return math.hypot(pose.x - before.x, pose.y - before.y) > _MOVED_M
