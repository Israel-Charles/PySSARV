"""What drivers share that pick a direction and steer toward it."""

from __future__ import annotations

import math
from typing import NamedTuple

import numpy as np

from pyssarv.car_specs import CarSpecs
from pyssarv.core import param
from pyssarv.driver import CarefulDriver, View
from pyssarv.messages import Drawing, DriveCommand, Scan, Shape

_EVERY = 3  # of so many beams, one is enough for a drawing


class Ahead(NamedTuple):
    """The part of a scan that a driver uses, from right to left."""

    angles: np.ndarray
    ranges: np.ndarray


class DirectionDriver(CarefulDriver):
    """Picks a direction in each scan and turns the wheels part of the way toward it.

    A driver of this kind provides `direction`.
    """

    class Params(CarefulDriver.Params):
        gain: float = param(
            0.5, min=0.0, max=2.0, step=0.05, shared=True,
            help="How far it turns the wheels, as a share of the angle to where it wants to go.",
        )  # fmt: skip
        view: float = param(
            180.0, min=60.0, max=360.0, step=5.0, unit="deg", shared=True,
            help="How much of the scan it uses, centered on straight ahead.",
        )  # fmt: skip

    def direction(self, now: View) -> tuple[float, list[Shape]]:
        """Where to go, as an angle to the left of straight ahead, and drawings."""
        raise NotImplementedError

    def drive(self, now: View) -> tuple[DriveCommand, Drawing]:
        toward, shapes = self.direction(now)
        most = now.car.max_steering
        angle = max(-most, min(most, self.params.gain * toward))
        return DriveCommand(self.speed(angle, now), angle), Drawing(tuple(shapes), from_car=True)


def ahead(scan: Scan, view: float, farthest: float) -> Ahead:
    """The beams within `view` degrees around straight ahead, cut off at a distance."""
    angles = scan.angles
    seen = np.abs(angles) <= math.radians(view) / 2 + 1e-9
    return Ahead(angles[seen], np.minimum(scan.ranges[seen], farthest))


def runs(chosen: np.ndarray) -> np.ndarray:
    """Where neighbors are chosen: one row for each run, with its first and the one after it."""
    edges = np.flatnonzero(np.diff(np.concatenate([[False], chosen, [False]])))
    return edges.reshape(-1, 2)


def longest(chosen: np.ndarray) -> tuple[int, int]:
    """The longest run of chosen ones, or an empty one."""
    found = runs(chosen)
    if not len(found):
        return 0, 0
    first, end = found[(found[:, 1] - found[:, 0]).argmax()]
    return int(first), int(end)


def farthest_beam(ranges: np.ndarray) -> int:
    """The beam that gets farthest. If neighbors get equally far, the one in their middle."""
    first, end = longest(ranges == ranges.max())
    return (first + end - 1) // 2


def ends(car: CarSpecs, angles: np.ndarray, ranges: np.ndarray) -> np.ndarray:
    """Where beams end, seen from the rear axle."""
    return np.stack([car.lidar_forward + ranges * np.cos(angles), ranges * np.sin(angles)], axis=1)


def fan(car: CarSpecs, angles: np.ndarray, ranges: np.ndarray, color: str = "clear") -> Shape:
    """The ground that some neighboring beams cross."""
    lidar = np.array([[car.lidar_forward, 0.0]])
    if len(angles) > _EVERY:
        angles, ranges = (np.append(one[::_EVERY], one[-1]) for one in (angles, ranges))
    return Shape("area", np.concatenate([lidar, ends(car, angles, ranges)]), color)


def target(car: CarSpecs, angle: float, distance: float) -> list[Shape]:
    """A line to where the driver steers, and a ring there."""
    line = ends(car, np.full(2, angle), np.array([0.0, distance]))
    return [Shape("line", line, "start"), Shape("mark", line[1:], "start", 14.0)]
