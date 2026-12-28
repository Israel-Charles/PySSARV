"""Following a wall, or the middle between two."""

from __future__ import annotations

import math
from typing import Any, Literal, NamedTuple

import numpy as np

from pyssarv.car_specs import CarSpecs
from pyssarv.core import param
from pyssarv.driver import DRIVER, Driver, View
from pyssarv.messages import STALE_S, Drawing, DriveCommand, Shape

_NEAREST_M = 0.6  # it looks at least this far ahead, also when slow
_FAR_M = 5.0  # a wall that is not seen counts as this far away
_STEEPEST = math.radians(45)  # toward a wall
_OPENING_M = 0.6  # least width of a way through
_EVERY = 8  # of so many hits, one is enough to find how far apart the walls are
_BESIDE = math.radians(20)  # from straight ahead, where the left and the right begin
_BEND = math.radians(30)  # with the opening this far to one side, it is all the way inside
_BULGE_M = 0.03  # more than the noise of the LiDAR
_CROSSING_S = 0.3  # to change from one side of the track to the other
_BRAKING = 4.0  # m/s^2
_STOPS_M = 0.4  # from the LiDAR to a wall ahead
_CREEP = 0.3  # m/s, so that recovery knows that it still wants to go on


class Room(NamedTuple):
    """The room between the side of the car and a wall, m."""

    now: float
    ahead: float  # from where the car gets if it goes straight on


@DRIVER.register("follow_wall")
class FollowWall(Driver):
    """Follows the left or right wall, the middle, or the inside of each bend.

    In a scan, the two walls of a track meet at the opening that the track leads through. The
    car looks at a place ahead, and steers so that it will have the right room to its wall there.
    """

    class Params(Driver.Params):
        side: Literal["left", "right", "middle", "inside"] = param(
            "left", shared=True,
            help="Which wall it follows. Inside is the wall on the inside of the next bend.",
        )  # fmt: skip
        distance: float = param(
            0.5, min=0.0, max=3.0, step=0.05, unit="m", shared=True,
            help="Room between the car's side and that wall. It never goes past the middle.",
        )  # fmt: skip
        look_ahead: float = param(
            0.35, min=0.0, max=2.0, step=0.05, unit="s", shared=True,
            help="How far ahead it looks, in time. Higher is smoother, but cuts corners.",
        )  # fmt: skip
        kp: float = param(
            1.0, min=0.0, max=5.0, step=0.1, unit="rad/m", shared=True,
            help="How far it turns the wheels for each meter that it is off.",
        )  # fmt: skip
        cornering: float = param(
            6.0, min=1.0, max=20.0, step=0.5, unit="m/s^2", shared=True,
            help="How hard it may corner. It slows down for bends that need more.",
        )  # fmt: skip

    def __init__(self, params: Any = None) -> None:
        super().__init__(params)
        self._inside = 0.0  # how far left of the middle it drives, from -1 to 1
        self._last = -math.inf

    def drive(self, now: View) -> tuple[DriveCommand, Drawing]:
        elapsed = now.now - self._last
        if elapsed > STALE_S or now.motion.speed < 0:
            elapsed = 0.0
            self.forget()
        self._last = now.now
        free = _straight_ahead(now)
        reach = max(_NEAREST_M, now.motion.speed * self.params.look_ahead)
        reach = max(0.05, min(reach, free - 0.05))
        left, right, opening, shapes = self.look(now, reach)
        off = self._off(left, right, opening, reach, elapsed)
        most = now.car.max_steering
        angle = max(-most, min(most, self.steer(off, elapsed)))
        place = np.array([[now.car.lidar_forward + reach, 0.0]])
        return DriveCommand(self._speed(angle, free, now.car), angle), Drawing(
            (*shapes, Shape("mark", place, "start", 14.0)), from_car=True
        )

    def forget(self) -> None:
        """Called when it begins to drive, or begins again."""
        self._inside = 0.0

    def look(self, now: View, reach: float) -> tuple[Room, Room, float, list[Shape]]:
        """The room to the left and to the right, the direction of the opening, and drawings."""
        lidar = np.array([now.car.lidar_forward, 0.0])
        points = now.points - lidar
        place, half = np.array([reach, 0.0]), now.car.width / 2
        first = _first_of_left_wall(points, self.params.side)
        rooms, shapes = [], []
        for name, wall in (("left", points[first:]), ("right", points[:first])):
            if not len(wall):
                rooms.append(Room(_FAR_M, _FAR_M))
                continue
            away = np.hypot(*(wall - place).T)
            here, there = float(np.hypot(*wall.T).min()), float(away.min())
            beside = np.hypot(wall[:, 0] - wall[:, 0].clip(0.0, reach), wall[:, 1]).min()
            if beside < here - _BULGE_M:  # the wall comes closer on the way there
                there = float(beside)
            rooms.append(Room(here - half, there - half))
            if self.params.side in (name, "middle", "inside"):
                nearest = wall[away.argmin()]
                shapes += [Shape("dots", wall + lidar, "clear", 9.0),
                           Shape("line", np.stack([place, nearest]) + lidar, "start")]  # fmt: skip
        opening = math.atan2(*points[min(first, len(points) - 1)][::-1]) if len(points) else 0.0
        return *rooms, opening, shapes

    def steer(self, off: float, elapsed: float) -> float:
        """The angle of the wheels, for a car that will be this many meters too far right."""
        return self.params.kp * off

    def _off(self, left: Room, right: Room, opening: float, reach: float, elapsed: float) -> float:
        """How far right of its place the car will be."""
        side, middle = self.params.side, (left.now + right.now) / 2
        wanted = min(self.params.distance, middle)
        if side == "left":
            off, change = left.now - wanted, left.ahead - left.now
        elif side == "right":
            off, change = wanted - right.now, right.now - right.ahead
        else:
            off = left.now - middle
            change = (left.ahead - left.now - right.ahead + right.now) / 2
            if side == "inside":
                bend = max(-1.0, min(1.0, opening / _BEND))
                self._inside += (bend - self._inside) * min(1.0, elapsed / _CROSSING_S)
                off += self._inside * (middle - wanted)
        # Far from its wall, it heads there at an angle. Otherwise it would go around in circles.
        most = reach * math.sin(_STEEPEST)
        return max(-most, min(most, off)) + change

    def _speed(self, angle: float, free: float, car: CarSpecs) -> float:
        curve = abs(math.tan(angle)) / car.wheelbase
        in_bend = math.sqrt(self.params.cornering / max(curve, 1e-6))
        to_stop = math.sqrt(2 * _BRAKING * max(free - _STOPS_M, 0.0))
        return min(self.params.speed, in_bend, max(to_stop, _CREEP))


def _straight_ahead(now: View) -> float:
    """How far from the LiDAR the first thing is that the car would hit going straight."""
    x, y = now.points.T
    in_the_way = (np.abs(y) < now.car.width / 2) & (x > now.car.lidar_forward)
    return float(x[in_the_way].min(initial=np.inf)) - now.car.lidar_forward


def _first_of_left_wall(points: np.ndarray, side: str) -> int:
    """Which hit is the first of the left wall. Those before it belong to the right one.

    The walls meet at an opening, where two neighboring hits are far apart. To find it, start at
    the nearest hit on the followed side, and go along that wall. In the middle, try both sides
    and take the wider opening. Without any, the way leads to the farthest hit.

    The car must fit through all the way there. So a box close to a wall is a part of that wall.
    """
    if len(points) < 2:
        return 0
    away, angles = np.hypot(*points.T), np.arctan2(points[:, 1], points[:, 0])
    apart = np.hypot(*np.diff(points, axis=0).T)
    jumps = 1 + np.flatnonzero(apart > _OPENING_M)
    first, last = 0, len(points) - 1
    ways = []
    if side != "right":
        last -= int(np.where(angles > _BESIDE, away, np.inf)[::-1].argmin())
        ways.append(jumps[jumps <= last][::-1])
    if side != "left":
        first = int(np.where(angles < -_BESIDE, away, np.inf).argmin())
        ways.append(jumps[jumps > first])
    openings = (next((one for one in way if _fits(points, one)), None) for way in ways)
    found = [int(one) for one in openings if one is not None]
    if found:
        return max(found, key=lambda one: apart[one - 1])
    return first + int(away[first : last + 1].argmax()) if first < last else 0


def _fits(points: np.ndarray, first: int) -> bool:
    """Whether the car fits between the two walls if the left one begins at this hit."""
    right, left = points[first - 1 :: -_EVERY], points[first::_EVERY]
    apart = right[:, None] - left[None]
    return bool((apart**2).sum(axis=2).min() > _OPENING_M**2)
