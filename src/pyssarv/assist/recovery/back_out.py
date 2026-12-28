"""Backing out."""

from __future__ import annotations

import math
from typing import Any, Literal, NamedTuple

import numpy as np

from pyssarv.assist import Situation
from pyssarv.assist.arcs import free_distances, lane, room_beside
from pyssarv.assist.recovery import RECOVERY, Recovery
from pyssarv.assist.recovery.memory import Memory
from pyssarv.car_specs import CarSpecs
from pyssarv.core import param
from pyssarv.messages import Advice, Drawing, Shape, wrap

_ANGLES = 21
_STANDS = 0.1  # m/s
_WAY_M = 0.4  # with this much room along some curve, the driver can go on
_STUCK_S = 1.0  # standing this long, it helps even if it sees a way
_NOT_MOVING_S = 0.5
_REST_S = 2.0  # before it tries again
_CREEP = 0.3  # m/s, where it does not know what is behind
_BESIDE_M = 0.05
_SMALLER_M = 0.04  # the most a wall that the car leans on makes it count as smaller
_BRAKING = 2.0  # m/s^2, to stop gently at the end
_STRAIGHT = math.radians(2)
_SEES_M = 3.0  # a gap that goes on for longer counts the same
_OLDER_M = 0.3
_WALL_M = 0.1  # hits this close to a line are in its way


class _Start(NamedTuple):
    at: float
    driven: float
    steering: float  # just before
    facing: float | None  # where the car should face in the end


@RECOVERY.register("back_out")
class BackOut(Recovery):
    """Backs up a little when the car stands and there is no way forward.

    It works while the driver asks to go forward. Letting go or reversing by hand ends it.
    """

    class Params(Recovery.Params):
        turn: Literal["gap", "opposite", "back", "straight"] = param(
            "gap", help="How it steers: to face the biggest gap, the opposite of before the "
            "crash, the same, which leads back the way it came, or not at all.",
        )  # fmt: skip
        distance: float = param(
            0.6, min=0.1, max=2.0, step=0.05, unit="m", help="How far it backs up, at most."
        )
        speed: float = param(
            0.8, min=0.2, max=2.0, step=0.1, unit="m/s", help="How fast it backs up."
        )
        wait: float = param(
            0.3, min=0.1, max=3.0, step=0.1, unit="s",
            help="How long the car must stand before it helps.",
        )  # fmt: skip
        margin: float = param(
            0.1, min=0.0, max=0.5, step=0.01, unit="m", help="Room to leave behind the car."
        )
        before: float = param(
            0.5, min=0.1, max=2.0, step=0.1, unit="m",
            help="For opposite: how much of the way before the crash it averages.",
        )  # fmt: skip

    def __init__(self, params: Any = None) -> None:
        super().__init__(params)
        self._memory = Memory()
        self._start: _Start | None = None
        self._stood_at: float | None = None  # since when
        self._moved_at = 0.0
        self._rests_until = -math.inf
        # Compile now rather than during the first step.
        free_distances(np.zeros((1, 2)), np.zeros(1), 0.4, -0.1, 0.1, 0.1)

    def advise(self, now: Situation) -> tuple[Advice, Drawing]:
        self._memory.update(now)
        if now.asked.speed <= 0:
            self._start, self._stood_at, self._rests_until = None, None, -math.inf
            return Advice(), Drawing()
        if now.now < self._rests_until:
            return Advice(unable="there is no way back"), Drawing()
        if self._start is None:
            if not self._is_stuck(now):
                return Advice(), Drawing()
            self._start, self._moved_at = self._plan(now), now.now
        return self._back_up(now, self._start)

    def _is_stuck(self, now: Situation) -> bool:
        if abs(now.motion.speed) > _STANDS:
            self._stood_at = None
            return False
        if self._stood_at is None:
            self._stood_at = now.now
        stood = now.now - self._stood_at
        if stood < self.params.wait:
            return False
        return stood >= max(_STUCK_S, self.params.wait) or _way_on(now) < _WAY_M

    def _plan(self, now: Situation) -> _Start:
        """Decide where to face, once, since the view changes while the car turns."""
        turn, before = self.params.turn, self._memory.steering(self.params.before)
        facing = None
        if turn == "gap" or (turn == "opposite" and abs(before) < _STRAIGHT):
            gap = _biggest_gap(self._points(now, _SEES_M), now.car, self._memory.way(1.0))
            facing = wrap(self._memory.place.heading + gap)
        return _Start(now.now, self._memory.driven, before, facing)

    def _back_up(self, now: Situation, start: _Start) -> tuple[Advice, Drawing]:
        p, car = self.params, now.car
        gone = start.driven - self._memory.driven
        left = p.distance - gone
        if abs(now.motion.speed) > _STANDS:
            self._moved_at = now.now
        blocked = now.now - self._moved_at > _NOT_MOVING_S and p.mode == "on"
        if left <= 0.02 or gone < -0.1 or (blocked and gone > 0.1):
            self._start = self._stood_at = None  # far enough, or the driver found a way
            return Advice(), Drawing()
        rooms, angles = self._rooms_behind(now, left)
        wanted = self._wanted(start, left, car)
        # The closest angle that is clear for the rest of the way, or else the longest way.
        off, clear = np.abs(angles - wanted), rooms >= left
        score = np.where(clear, 10 - off, rooms - 0.1 * off)
        best = int(score.argmax())
        room, angle = float(rooms[best]), float(angles[best])

        if blocked or room < 0.02:
            self._start, self._rests_until = None, now.now + _REST_S
            return Advice(unable="there is no way back"), Drawing()
        fastest = p.speed if self._memory.knows(left) else min(p.speed, _CREEP)
        speed = min(fastest, math.sqrt(2 * _BRAKING * room))
        shapes = [Shape("area", _lane_behind(angle, room, car), "clear")]
        if start.facing is not None:
            turn = start.facing - self._memory.place.heading
            shapes.append(
                Shape("line", np.array([[0, 0], [math.cos(turn), math.sin(turn)]]), "clear", 5.0)
            )
        return Advice(True, doing="backing up", speed=-speed, steering=angle), Drawing(
            tuple(shapes), from_car=True
        )

    def _wanted(self, start: _Start, left: float, car: CarSpecs) -> float:
        """How to steer. Going backward, wheels to the left turn the nose to the right."""
        if start.facing is not None:
            turn = wrap(start.facing - self._memory.place.heading)
            return math.atan(-turn / max(left, 0.1) * car.wheelbase)
        if self.params.turn == "straight":
            return 0.0
        if self.params.turn == "opposite":
            return -start.steering
        return self._memory.steering()

    def _rooms_behind(self, now: Situation, wanted: float) -> tuple[np.ndarray, np.ndarray]:
        """How far the car can back up at each angle, less the margin."""
        car, half = now.car, now.car.width / 2
        front, rear = car.corners()[0, 0], car.corners()[1, 0]
        reach = wanted + self.params.margin
        points = self._points(now, reach + math.hypot(front, half) + _BESIDE_M)
        sides = (
            half + max(-_SMALLER_M, min(gap, _BESIDE_M))
            for gap in room_beside(points, front, rear, half)
        )
        angles = np.linspace(-car.max_steering, car.max_steering, _ANGLES)
        # In a mirror, backward is forward.
        mirrored = free_distances(
            points * [-1, 1], np.tan(angles) / car.wheelbase, -rear, _SMALLER_M - front, *sides
        )[0]
        return np.minimum(mirrored - self.params.margin, wanted), angles

    def _points(self, now: Situation, within: float) -> np.ndarray:
        close = now.points[np.hypot(*now.points.T) < within]
        return np.concatenate([close, self._memory.hidden(now, within)])


def _way_on(now: Situation) -> float:
    """The most room ahead at any angle."""
    car, half = now.car, now.car.width / 2
    front, rear = car.corners()[0, 0], car.corners()[1, 0]
    curves = np.tan(np.linspace(-car.max_steering, car.max_steering, _ANGLES)) / car.wheelbase
    sides = (
        half + max(-_SMALLER_M, min(gap, 0.0)) for gap in room_beside(now.points, front, rear, half)
    )
    return float(free_distances(now.points, curves, front, rear, *sides)[0].max())


def _biggest_gap(points: np.ndarray, car: CarSpecs, been: np.ndarray) -> float:
    """The direction with the most room for the car that does not lead back where it has been."""
    directions = np.radians(np.arange(-175, 181, 5))
    ways = np.stack([np.cos(directions), np.sin(directions)], axis=1)
    along, across = ways @ points.T, ways @ (points[:, ::-1] * [-1, 1]).T
    hit = (np.abs(across) < car.width / 2 + _BESIDE_M) & (along > 0)
    rooms = np.where(hit, along, _SEES_M).min(axis=1, initial=_SEES_M)
    score = rooms - 0.1 * np.abs(directions)  # of equal ones, the one that needs less turning
    for best in (-score).argsort():
        if not _leads_back(ways[best] * rooms[best], been, points):
            return float(directions[best])
    return float(directions[score.argmax()])


def _leads_back(end: np.ndarray, been: np.ndarray, points: np.ndarray) -> bool:
    """Whether a place is beside an older part of the way the car came, with no wall between."""
    if not len(been):
        return False
    beside = been[np.hypot(*(been - end).T).argmin()]
    if math.dist(beside, been[-1]) < _OLDER_M:
        return False
    across = beside - end
    share = np.clip((points - end) @ across / max(across @ across, 1e-9), 0.0, 1.0)
    away = np.hypot(*(points - end - share[:, None] * across).T)
    # The end of a gap is close to a wall itself, which does not count.
    between = share * np.hypot(*across) > 2 * _WALL_M
    return not np.any((away < _WALL_M) & between)


def _lane_behind(angle: float, room: float, car: CarSpecs) -> np.ndarray:
    rear = car.corners()[1, 0]
    return lane(math.tan(angle) / car.wheelbase, -rear, room, car.width / 2) * [-1, 1]
