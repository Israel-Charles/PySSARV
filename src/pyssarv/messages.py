"""What modules send each other.

Units are SI. Positions are in the map frame, x forward and y left from the car's view when its
heading is 0. Angles are in radians, counter-clockwise positive.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import NamedTuple

import numpy as np

# A command older than this stops the car.
STALE_S = 0.25


class Pose(NamedTuple):
    x: float
    y: float
    heading: float

    def to_map(self, points: np.ndarray) -> np.ndarray:
        """Turn points given relative to this pose, one per row, into map points."""
        c, s = math.cos(self.heading), math.sin(self.heading)
        return np.asarray(points) @ np.array([[c, s], [-s, c]]) + (self.x, self.y)


@dataclass(frozen=True)
class ManualInput:
    """What a person asks for, from -1 to 1. Positive is forward and left."""

    throttle: float = 0.0
    steering: float = 0.0
    active: bool = False  # false when nothing is pressed


@dataclass(frozen=True)
class DriveCommand:
    """The speed and front wheel angle the car should have."""

    speed: float
    steering: float


@dataclass(frozen=True)
class ControlState:
    """Who is driving."""

    source: str  # none when nobody is
    held: bool


@dataclass(frozen=True)
class CarState:
    """Where the car is and how it moves. The pose is that of the middle of the rear axle."""

    pose: Pose
    speed: float
    side_speed: float
    yaw_rate: float
    steering: float
    acceleration: float
    touching: bool  # a wall
    contacts: int


@dataclass(frozen=True, eq=False)
class Scan:
    """One LiDAR turn. Beam `i` points at `first_angle + i * step` from the car's heading."""

    ranges: np.ndarray
    first_angle: float
    step: float
    max_range: float  # also the value of a beam that hits nothing

    @property
    def angles(self) -> np.ndarray:
        return self.first_angle + self.step * np.arange(self.ranges.size)


@dataclass(frozen=True, eq=False)
class Scale:
    """Colors each dot by a number. The page shows what the colors stand for."""

    label: str
    values: np.ndarray  # one per dot
    low: float  # where the colors start, above zero for a `log` scale
    high: float  # where they end
    unit: str = ""
    log: bool = False  # the same change of color for each doubling, rather than for each step


@dataclass(frozen=True, eq=False)
class Shape:
    """Something to draw on the map. `size` is in pixels for dots and lines."""

    kind: str  # dots, line or area
    points: np.ndarray  # one row per point, in the map frame
    color: str | Scale  # a CSS color, a name from the page's palette, or a scale for dots
    size: float = 2.0


@dataclass(frozen=True, eq=False)
class Drawing:
    """The shapes of one layer. A module draws by writing one to a topic called `draw_<layer>`."""

    shapes: Sequence[Shape] = field(default_factory=tuple)


def wrap(angle: float) -> float:
    """The same angle, from -pi to pi."""
    return math.remainder(angle, math.tau)
