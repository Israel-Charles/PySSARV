"""Automatic emergency braking. Each file in this folder adds a way to see a crash coming."""

from __future__ import annotations

import math
from typing import ClassVar

from pyssarv.assist import Assist
from pyssarv.car_specs import CarSpecs
from pyssarv.core import Family, param


class Braking(Assist):
    """Keeps the car slow enough to stop before it touches something ahead.

    A method finds out how much room there is. Reversing is never limited: a LiDAR that sees
    270 degrees does not see what is straight behind.
    """

    topic: ClassVar = "brake_assist"

    class Params(Assist.Params):
        reaction: float = param(
            0.15, min=0.0, max=1.0, step=0.01, unit="s", help="Until the car starts to slow down."
        )
        margin: float = param(
            0.15, min=0.0, max=1.0, step=0.01, unit="m", help="Room to leave ahead of the car."
        )
        braking: int = param(
            80, min=10, max=100, step=5, unit="%", help="Share of the car's braking to count on."
        )

    def stopping_distance(self, speed: float, car: CarSpecs) -> float:
        """Meters from the decision to brake until the car stands, with the margin."""
        speed = max(speed, 0.0)
        braking = speed**2 / (2 * self._deceleration(car))
        return speed * self.params.reaction + braking + self.params.margin

    def safe_speed(self, room: float, speed: float, car: CarSpecs) -> float:
        """The speed to ask for now, so that the car can still stop within `room` meters.

        By the time the car reacts it has come closer, and from there it must be able to stop.
        """
        left = room - self.params.margin - max(speed, 0.0) * self.params.reaction
        return math.sqrt(2 * self._deceleration(car) * max(left, 0.0))

    def _deceleration(self, car: CarSpecs) -> float:
        return self.params.braking / 100 * car.max_braking


BRAKING = Family("brake_assist", Braking, package=__name__)
