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

    def from_map(self, points: np.ndarray) -> np.ndarray:
        """The other way: turn map points into points relative to this pose."""
        c, s = math.cos(self.heading), math.sin(self.heading)
        return (np.asarray(points) - (self.x, self.y)) @ np.array([[c, -s], [s, c]])


@dataclass(frozen=True)
class ManualInput:
    """What a person asks for, from -1 to 1. Positive is forward and left."""

    throttle: float = 0.0
    steering: float = 0.0
    active: bool = False  # false when nothing is pressed
    driver: bool = False  # held to let the driver drive, on a real car


@dataclass(frozen=True)
class DriveCommand:
    """The speed and front wheel angle the car should have."""

    speed: float
    steering: float


@dataclass(frozen=True)
class Advice:
    """What an assist wants the car to do. The default leaves the driver alone.

    `strength` is how much of the way the command is moved toward it, from 0 to 1. The advice
    with the highest `priority` has the last word.
    """

    acting: bool = False  # it has something to say right now
    doing: str = "helping"  # what that is, in a few words for the driver
    unable: str = ""  # why it cannot help at all, if so
    strength: float = 1.0
    priority: int = 5
    fastest: float = math.inf  # speed limits, forward and in reverse
    fastest_back: float = math.inf
    speed: float | None = None  # wanted instead of the driver's
    steering: float | None = None


@dataclass(frozen=True)
class ControlState:
    """Who is driving, and which assists have something to say."""

    source: str  # gamepad, keyboard, car_gamepad, program, driver, or none when nobody is
    held: bool
    helping: tuple[str, ...] = ()  # change the command
    showing: tuple[str, ...] = ()  # only show what they would do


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
    laps: int  # full ones, since the car was put down


@dataclass(frozen=True)
class Odometry:
    """How the car moves, as measured on the car itself."""

    speed: float
    yaw_rate: float


@dataclass(frozen=True)
class Telemetry:
    """What the motor controller reports. The servo reports nothing, so `steering` is its order."""

    speed: float
    distance: float  # since the controller was switched on, less when going back
    steering: float
    motor_current: float  # A
    battery_current: float
    battery_voltage: float  # V
    board_temperature: float  # degrees Celsius
    motor_temperature: float
    fault: str  # empty if there is none
    timed_out: bool  # it has not been told to drive for a while, and lets go of the motor
    battery_charge: float | None = None  # from 0 to 1, judged by the voltage


@dataclass(frozen=True)
class Imu:
    """How the car turns and is pushed, in rad/s and m/s^2. Standing level, only `up` is not 0."""

    yaw_rate: float
    forward: float
    left: float
    up: float


@dataclass(frozen=True)
class Device:
    """Whether something connected to the car answers."""

    ready: bool
    about: str = ""  # what it is, once it has answered
    problem: str = ""  # why it does not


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


def distance_colors(ranges: np.ndarray, far: float) -> Scale:
    """Colors for LiDAR hits: red for near ones. Closer than 0.3 m, they all look the same."""
    return Scale("LiDAR distance", ranges, 0.3, far, "m", log=True)


@dataclass(frozen=True, eq=False)
class Shape:
    """Something to draw on the map. `size` is in pixels, and an area has none."""

    kind: str  # dots, line, area, or mark: a ring around each point, on top of all else
    points: np.ndarray  # one row per point, in the map frame unless the drawing says otherwise
    color: str | Scale  # a CSS color, a name from the page's palette, or a scale for dots
    size: float = 2.0


@dataclass(frozen=True, eq=False)
class Drawing:
    """The shapes of one layer. A module draws by writing one to a topic called `draw_<layer>`."""

    shapes: Sequence[Shape] = field(default_factory=tuple)
    from_car: bool = False  # the points are seen from the rear axle, and move with the car


def wrap(angle: float) -> float:
    """The same angle, from -pi to pi."""
    return math.remainder(angle, math.tau)
