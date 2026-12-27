"""Automatic emergency braking. Each file in this folder adds a way to see a crash coming."""

from __future__ import annotations

from typing import ClassVar

import numpy as np

from pyssarv.assist import Assist
from pyssarv.car_specs import CarSpecs
from pyssarv.core import Family, param
from pyssarv.messages import Advice, DriveCommand, Odometry

_CLEARLY_LESS = 0.9  # a limit below this share of the speed slows the car down
_CRAWL = 0.5  # m/s: a limit below this brings the car to a stop, or holds it


class Braking(Assist):
    """Keeps the car slow enough to stop before it touches something ahead.

    A method finds out how much room there is. Reversing is never limited: a LiDAR that sees
    270 degrees does not see what is straight behind.
    """

    topic: ClassVar = "brake_assist"

    class Params(Assist.Params):
        reaction: float = param(
            0.15, min=0.0, max=1.0, step=0.01, unit="s",
            help="Time it expects to pass until the car slows down. Higher brakes earlier.",
        )  # fmt: skip
        margin: float = param(
            0.15, min=0.0, max=1.0, step=0.01, unit="m",
            help="Room to leave between the car and the wall ahead.",
        )  # fmt: skip
        braking: int = param(
            80, min=10, max=100, step=5, unit="%",
            help="How strong it expects the brakes to be. 100 is the most the car can do on a good "
            "floor. Lower brakes earlier and more gently.",
        )  # fmt: skip

    def stopping_distance(self, speed: float, car: CarSpecs) -> float:
        """Meters from the decision to brake until the car stands, with the margin."""
        speed = max(speed, 0.0)
        braking = speed**2 / (2 * self._deceleration(car))
        return speed * self.params.reaction + braking + self.params.margin

    def safe_speed(
        self, room: float | np.ndarray, speed: float | np.ndarray, car: CarSpecs
    ) -> np.ndarray:
        """The speed to ask for now, so that the car can still stop within `room` meters.

        By the time the car reacts it has come closer, and from there it must be able to stop.
        `room` does not include the margin.
        """
        left = room - np.maximum(speed, 0.0) * self.params.reaction
        return np.sqrt(2 * self._deceleration(car) * np.maximum(left, 0.0))

    def brakes(self, fastest: float, motion: Odometry, asked: DriveCommand) -> bool:
        """Whether a limit slows the car down or holds it, and does not only cap the throttle."""
        slower = fastest < _CLEARLY_LESS * motion.speed or fastest < _CRAWL
        return asked.speed > fastest and slower

    def limit(self, fastest: float, motion: Odometry, asked: DriveCommand) -> Advice:
        """Advice to go no faster than this."""
        doing = "braking" if self.brakes(fastest, motion, asked) else "limiting speed"
        return Advice(asked.speed > fastest, fastest=fastest, doing=doing)

    def _deceleration(self, car: CarSpecs) -> float:
        return self.params.braking / 100 * car.max_braking


BRAKING = Family("brake_assist", Braking, package=__name__)
