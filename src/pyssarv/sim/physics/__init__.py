"""How a simulated car moves. Each file in this folder adds a model."""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from typing import Any, ClassVar, NamedTuple

import numpy as np

from pyssarv.car_specs import CarSpecs
from pyssarv.core import Family, Inputs, Module, ModuleParams, param, rate
from pyssarv.maps import Track
from pyssarv.messages import STALE_S, CarState, Drawing, DriveCommand, Pose, Shape, wrap

_SUBSTEP_S = 0.005
_LONGEST_STEP_S = 0.25  # time beyond this is skipped, such as after the computer slept
_SAME_CONTACT_S = 0.3
_OUTLINE_SPACING_M = 0.05
# What a new model takes over from the one it replaces.
_KEPT = (
    "_motion",
    "_steering",
    "_acceleration",
    "_last",
    "_track",
    "_placement",
    "_contacts",
    "_touched_at",
)


class Motion(NamedTuple):
    """Position and speeds of the middle of the rear axle. Speeds are along and across the car."""

    x: float
    y: float
    heading: float
    forward: float
    side: float
    yaw_rate: float


class Physics(Module):
    """The parts every model shares: steering and motor limits, walls, and being placed.

    A model provides `move`.
    """

    inputs: ClassVar = {
        "car_specs": CarSpecs,
        "command": DriveCommand,
        "track": Track,
        "placement": Pose,
    }
    outputs: ClassVar = {"true_state": CarState, "draw_car": Drawing}

    class Params(ModuleParams):
        rate_hz: float = rate(100.0)
        speed_gain: float = param(
            8.0, min=0.5, max=50.0, step=0.5, unit="1/s", help="How hard it chases the asked speed."
        )

    def __init__(self, params: Any = None) -> None:
        super().__init__(params)
        self._motion = Motion(0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
        self._steering = 0.0
        self._acceleration = 0.0
        self._last: float | None = None
        self._track: Track | None = None
        self._placement: Pose | None = None
        self._contacts = 0
        self._touched_at = -math.inf

    def move(
        self, motion: Motion, steering: float, acceleration: float, car: CarSpecs, dt: float
    ) -> Motion:
        """The motion `dt` seconds later."""
        raise NotImplementedError

    def hand_over(self) -> dict[str, Any]:
        return {name: getattr(self, name) for name in _KEPT}

    def take_over(self, state: Mapping[str, Any]) -> None:
        for name in _KEPT:
            setattr(self, name, state.get(name, getattr(self, name)))

    def step(self, inputs: Inputs, now: float) -> dict[str, Any] | None:
        track = inputs["track"]
        if track is None:
            return None
        car = inputs["car_specs"] or CarSpecs()
        if track is not self._track:
            self._track = track
            self._stand_at(track.start)
        elif inputs["placement"] is not self._placement:
            self._stand_at(inputs["placement"])
        self._placement = inputs["placement"]

        command = inputs["command"]
        if command is None or inputs.age("command") > STALE_S:
            command = DriveCommand(0.0, self._steering)
        elapsed = 0.0 if self._last is None else min(now - self._last, _LONGEST_STEP_S)
        self._last = now
        touching = self._advance(command, car, track, elapsed)
        if touching:
            if now - self._touched_at > _SAME_CONTACT_S:
                self._contacts += 1
            self._touched_at = now
        motion = self._motion
        state = CarState(
            pose=Pose(motion.x, motion.y, motion.heading),
            speed=motion.forward,
            side_speed=motion.side,
            yaw_rate=motion.yaw_rate,
            steering=self._steering,
            acceleration=self._acceleration,
            touching=touching,
            contacts=self._contacts,
        )
        return {"true_state": state, "draw_car": _draw(state, car)}

    def _stand_at(self, pose: Pose) -> None:
        self._motion = Motion(*pose, 0.0, 0.0, 0.0)
        self._steering = self._acceleration = 0.0
        self._contacts = 0
        self._touched_at = -math.inf

    def _advance(self, command: DriveCommand, car: CarSpecs, track: Track, elapsed: float) -> bool:
        """Move through `elapsed` seconds in small steps. Returns whether a wall was touched."""
        count = math.ceil(elapsed / _SUBSTEP_S - 1e-9)
        if count == 0:
            return False
        dt = elapsed / count
        speed = _clip(command.speed, car.max_speed)
        steering = _clip(command.steering, car.max_steering)
        outline = car.outline(_OUTLINE_SPACING_M)
        touching = False
        for _ in range(count):
            self._steering += _clip(steering - self._steering, car.steering_speed * dt)
            motion = self._motion
            asked = (speed - motion.forward) * self.params.speed_gain
            limit = car.max_acceleration if asked * motion.forward >= 0 else car.max_braking
            self._acceleration = _clip(asked, limit)
            following = self.move(motion, self._steering, self._acceleration, car, dt)
            following = following._replace(heading=wrap(following.heading))
            # A car that already overlaps a wall, after being made longer, may still drive out.
            if _hits(track, following, outline) and not _hits(track, motion, outline):
                following = Motion(motion.x, motion.y, motion.heading, 0.0, 0.0, 0.0)
                self._acceleration = 0.0
                touching = True
            self._motion = following
        return touching


def runge_kutta(rates: Callable[[Motion], tuple[float, ...]], motion: Motion, dt: float) -> Motion:
    """Integrate `rates` over `dt` with the classic fourth-order method."""
    k1 = rates(motion)
    k2 = rates(Motion(*(m + 0.5 * dt * k for m, k in zip(motion, k1, strict=True))))
    k3 = rates(Motion(*(m + 0.5 * dt * k for m, k in zip(motion, k2, strict=True))))
    k4 = rates(Motion(*(m + dt * k for m, k in zip(motion, k3, strict=True))))
    return Motion(
        *(
            m + dt / 6 * (a + 2 * b + 2 * c + d)
            for m, a, b, c, d in zip(motion, k1, k2, k3, k4, strict=True)
        )
    )


def fits(track: Track, car: CarSpecs, pose: Pose) -> bool:
    """Whether the car can stand there without touching a wall."""
    return not _hits(track, pose, car.outline(_OUTLINE_SPACING_M))


def _hits(track: Track, at: Pose | Motion, outline: np.ndarray) -> bool:
    return not track.is_free(Pose(at.x, at.y, at.heading).to_map(outline)).all()


def _clip(value: float, limit: float) -> float:
    return max(-limit, min(limit, value))


def _draw(state: CarState, car: CarSpecs) -> Drawing:
    corners = car.corners()
    shapes = [Shape("area", state.pose.to_map(corners), "touching" if state.touching else "car")]
    tire, inside = 0.16 * car.wheelbase, 0.8 * car.width / 2
    for x, angle in ((0.0, 0.0), (car.wheelbase, state.steering)):
        along = np.array([math.cos(angle), math.sin(angle)]) * tire
        for side in (inside, -inside):
            middle = np.array([x, side])
            line = state.pose.to_map(np.stack([middle - along, middle + along]))
            shapes.append(Shape("line", line, "car-detail", 2.0))
    return Drawing(tuple(shapes))


PHYSICS = Family("physics", Physics, package=__name__)
