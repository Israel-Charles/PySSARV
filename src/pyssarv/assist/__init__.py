"""Assists: help for whoever drives, a person or a program.

An assist never drives. It writes advice, and `control` applies it to what the driver asks for.
"""

from __future__ import annotations

import dataclasses
import functools
from dataclasses import dataclass
from typing import Any, ClassVar, Literal

import numpy as np

from pyssarv.car_specs import CarSpecs
from pyssarv.core import Inputs, Module, ModuleParams, param, rate
from pyssarv.maps import Track
from pyssarv.messages import STALE_S, Advice, Drawing, DriveCommand, Odometry, Pose, Scan


@dataclass(frozen=True, eq=False)
class Situation:
    """What an assist knows when it is asked for advice."""

    points: np.ndarray  # LiDAR hits, one per row, seen from the middle of the rear axle
    motion: Odometry
    asked: DriveCommand  # by whoever drives
    steering: float  # sent to the car last, so with the help of every assist
    car: CarSpecs = dataclasses.field(default_factory=CarSpecs)
    now: float = 0.0
    pose: Pose | None = None
    track: Track | None = None


class Assist(Module):
    """The parts every assist shares. It reads only what a real car can know.

    A kind of assist sets `topic`, which is also the name of its slot. A method provides `advise`.
    """

    topic: ClassVar[str]
    inputs: ClassVar = {
        "car_specs": CarSpecs,
        "scan": Scan,
        "odometry": Odometry,
        "asked": DriveCommand,
        "command": DriveCommand,
        "pose": Pose,
        "track": Track,
    }

    class Params(ModuleParams):
        rate_hz: float = rate(100.0)
        mode: Literal["off", "show", "on"] = param(
            "off", shared=True, help="Show draws what it would do, but leaves the car alone."
        )
        strength: int = param(
            100, min=0, max=100, step=5, unit="%", shared=True,
            help="How far it moves the command toward what it wants. At 100 it takes over.",
        )  # fmt: skip
        priority: int = param(
            5, min=1, max=9, shared=True, help="The assist with the highest has the last word."
        )

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        if hasattr(cls, "topic"):
            cls.outputs = {cls.topic: Advice, f"draw_{cls.topic}": Drawing}

    def advise(self, now: Situation) -> tuple[Advice, Drawing]:
        """What to do, and what to draw. Strength and priority are filled in afterwards."""
        raise NotImplementedError

    def step(self, inputs: Inputs, now: float) -> dict[str, Any]:
        p = self.params
        known = all(inputs.age(name) <= STALE_S for name in ("scan", "odometry", "asked"))
        if p.mode == "off" or not known:
            return {self.topic: Advice(), f"draw_{self.topic}": Drawing()}
        car, motion, asked = inputs["car_specs"] or CarSpecs(), inputs["odometry"], inputs["asked"]
        sent = inputs["command"] if inputs.age("command") <= STALE_S else asked
        advice, drawing = self.advise(
            Situation(
                points=hits(inputs["scan"], car, motion, inputs.age("scan")),
                motion=motion,
                asked=asked,
                steering=max(-car.max_steering, min(car.max_steering, sent.steering)),
                car=car,
                now=now,
                pose=inputs["pose"] if inputs.age("pose") <= STALE_S else None,
                track=inputs["track"],
            )
        )
        strength = p.strength / 100 if p.mode == "on" else 0.0
        advice = dataclasses.replace(advice, strength=strength, priority=p.priority)
        return {self.topic: advice, f"draw_{self.topic}": drawing}


def hits(scan: Scan, car: CarSpecs, motion: Odometry, age: float) -> np.ndarray:
    """What the LiDAR hit `age` seconds ago, seen from where the rear axle is by now."""
    return passed(_seen(scan, car), motion, age)


@functools.lru_cache(maxsize=2)
def _seen(scan: Scan, car: CarSpecs) -> np.ndarray:
    """The hits from where the rear axle was. Worked out once per scan, for all assists."""
    hit = scan.ranges < scan.max_range
    ranges, angles = scan.ranges[hit], scan.angles[hit]
    return np.stack([car.lidar_forward + ranges * np.cos(angles), ranges * np.sin(angles)], axis=1)


def passed(points: np.ndarray, motion: Odometry, seconds: float) -> np.ndarray:
    """The same points, seen from where the car is `seconds` later if it goes on as it does."""
    return Pose(motion.speed * seconds, 0.0, motion.yaw_rate * seconds).from_map(points)
