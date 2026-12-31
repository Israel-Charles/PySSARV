"""How a simulated car moves. Each file in this folder adds a model."""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from typing import Any, ClassVar, Literal, NamedTuple

import numpy as np

from pyssarv.car_specs import CarSpecs
from pyssarv.core import Family, Inputs, Module, ModuleParams, param, rate
from pyssarv.maps import Track
from pyssarv.maps.track import interpolate
from pyssarv.messages import (
    STALE_S,
    CarState,
    Drawing,
    DriveCommand,
    Odometry,
    Pose,
    Shape,
    wrap,
)
from pyssarv.sim import contact
from pyssarv.sim.laps import LapCounter

_SUBSTEP_S = 0.005
_MOVE_AT_WALLS_M = 0.02  # at a time, so that a car that stops at a wall is close to it
_LONGEST_STEP_S = 0.25  # time beyond this is skipped, such as after the computer slept
_SAME_CONTACT_S = 0.3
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
    "_laps",
)


class Motion(NamedTuple):
    """Position and speeds of the middle of the rear axle. Speeds are along and across the car."""

    x: float
    y: float
    heading: float
    forward: float
    side: float
    yaw_rate: float


class WallParams(ModuleParams):
    rate_hz: float = rate(100.0)
    at_walls: Literal["slide", "stop"] = param(
        "slide", help="Slide along a wall, or stop dead at the first touch."
    )
    wall_friction: float = param(
        0.3, min=0.0, max=2.0, step=0.05, help="How much a wall slows a car that slides."
    )


class Physics(Module):
    """The parts every model shares: steering and motor limits, walls, and being placed.

    A model provides `move`, and may say where its `weight` is.
    """

    inputs: ClassVar = {
        "car_specs": CarSpecs,
        "command": DriveCommand,
        "track": Track,
        "placement": Pose,
    }
    outputs: ClassVar = {
        "true_state": CarState,
        "odometry": Odometry,
        "pose": Pose,
        "draw_car": Drawing,
    }

    class Params(WallParams):
        speed_gain: float = param(
            8.0, min=0.5, max=50.0, step=0.5, unit="1/s", help="How hard it chases the asked speed."
        )

    def __init__(self, params: Any = None) -> None:
        super().__init__(params)
        # Compile now rather than at the first wall.
        interpolate(np.zeros((2, 2)), np.zeros((1, 2)))
        self._motion = Motion(0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
        self._steering = 0.0
        self._acceleration = 0.0
        self._last: float | None = None
        self._track: Track | None = None
        self._placement: Pose | None = None
        self._contacts = 0
        self._touched_at = -math.inf
        self._laps = LapCounter()

    def move(
        self, motion: Motion, steering: float, acceleration: float, car: CarSpecs, dt: float
    ) -> Motion:
        """The motion `dt` seconds later."""
        raise NotImplementedError

    def weight(self, car: CarSpecs) -> tuple[float, float]:
        """Meters from the rear axle to the center of mass, and how far the mass is spread."""
        return car.wheelbase / 2, math.hypot(car.length, car.width) / math.sqrt(12)

    def wanted(self, inputs: Inputs) -> DriveCommand:
        """The speed and wheel angle to go for."""
        command = inputs["command"]
        if command is None or inputs.age("command") > STALE_S:
            return DriveCommand(0.0, self._steering)
        return command

    def accelerate(self, speed: float, motion: Motion, car: CarSpecs, dt: float) -> float:
        """How hard the motor pushes to reach `speed`."""
        asked = (speed - motion.forward) * self.params.speed_gain
        limit = car.max_acceleration if asked * motion.forward >= 0 else car.max_braking
        return _clip(asked, limit)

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
            self._stand_at(track.start, track, car)
        elif inputs["placement"] is not self._placement:
            self._stand_at(inputs["placement"], track, car)
        self._placement = inputs["placement"]

        command = self.wanted(inputs)
        elapsed = 0.0 if self._last is None else min(now - self._last, _LONGEST_STEP_S)
        self._last = now
        before = Pose(*self._motion[:3])
        touching = self._advance(command, car, track, elapsed)
        if touching:
            if now - self._touched_at > _SAME_CONTACT_S:
                self._contacts += 1
            self._touched_at = now
        motion = self._motion
        pose = Pose(*motion[:3])
        self._laps.move(before, pose, car)
        state = CarState(
            pose=pose,
            speed=motion.forward,
            side_speed=motion.side,
            yaw_rate=motion.yaw_rate,
            steering=self._steering,
            acceleration=self._acceleration,
            touching=touching,
            contacts=self._contacts,
            laps=self._laps.count,
        )
        return {
            "true_state": state,
            "odometry": Odometry(motion.forward, motion.yaw_rate),
            "pose": pose,
            "draw_car": draw_car(state, car),
        }

    def _stand_at(self, pose: Pose, track: Track, car: CarSpecs) -> None:
        self._motion = Motion(*pose, 0.0, 0.0, 0.0)
        self._steering = self._acceleration = 0.0
        self._contacts = 0
        self._touched_at = -math.inf
        self._laps.begin(track, pose, car)

    def _advance(self, command: DriveCommand, car: CarSpecs, track: Track, elapsed: float) -> bool:
        """Move through `elapsed` seconds in small steps. Returns whether a wall was touched."""
        count = math.ceil(elapsed / _SUBSTEP_S - 1e-9)
        if count == 0:
            return False
        outline = _outline(track, car)
        farthest = float(np.hypot(*outline.T).max())
        motion = self._motion
        fastest = math.hypot(motion.forward, motion.side) + abs(motion.yaw_rate) * farthest
        travel = (fastest + car.max_acceleration * elapsed) * elapsed
        room = float(track.clearance(np.array([motion.x, motion.y]))) - 2 * track.resolution
        near = room < farthest + travel
        if near:
            count = max(count, math.ceil(travel / _MOVE_AT_WALLS_M))
        dt = elapsed / count
        speed = _clip(command.speed, car.max_speed)
        steering = _clip(command.steering, car.max_steering)
        touching = False
        for _ in range(count):
            self._steering += _clip(steering - self._steering, car.steering_speed * dt)
            motion = self._motion
            self._acceleration = self.accelerate(speed, motion, car, dt)
            following = self.move(motion, self._steering, self._acceleration, car, dt)
            following = following._replace(heading=wrap(following.heading))
            if near:
                following, touched = self._meet_walls(track, motion, following, outline, car)
                touching = touching or touched
            self._motion = following
        return touching

    def _meet_walls(
        self, track: Track, before: Motion, after: Motion, outline: np.ndarray, car: CarSpecs
    ) -> tuple[Motion, bool]:
        if self.params.at_walls == "stop":
            motion, touched = contact.stop(track, before, after, outline)
            if touched:
                self._acceleration = 0.0
            return motion, touched
        friction = self.params.wall_friction
        return contact.slide(track, before, after, outline, friction, self.weight(car))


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
    return contact.depth(track, pose, _outline(track, car)) <= 0


def _outline(track: Track, car: CarSpecs) -> np.ndarray:
    """Points around the car, close enough together that a wall does not fit between them."""
    return car.outline(max(track.resolution / 2, 0.01))


def _clip(value: float, limit: float) -> float:
    return max(-limit, min(limit, value))


def draw_car(state: CarState, car: CarSpecs) -> Drawing:
    """The car from above, with its front wheels as they are steered."""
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
