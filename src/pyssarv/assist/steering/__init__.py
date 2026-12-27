"""Help with steering. Each file in this folder adds a way to know where the car should go."""

from __future__ import annotations

import math
from typing import ClassVar

from pyssarv.assist import Assist, Situation
from pyssarv.core import Family, param
from pyssarv.messages import Advice, Drawing

_ROLLING = 0.3  # m/s: below this, a car whose driver has let go is left alone
_NOTHING = 0.005  # rad: a smaller change is not worth making


class Steering(Assist):
    """Turns the wheels when the driver steers somewhere the car should not go.

    A method finds the angle. It is only asked while the car goes forward.
    """

    topic: ClassVar = "steer_assist"

    class Params(Assist.Params):
        priority: int = param(
            3, min=1, max=9, shared=True, help="The assist with the highest has the last word."
        )
        cornering: float = param(
            6.0, min=1.0, max=20.0, step=0.5, unit="m/s^2",
            help="How hard it may corner. Too much for the floor makes the car slide.",
        )  # fmt: skip

    def angle(self, now: Situation) -> tuple[float | None, Drawing]:
        """Where the front wheels should point, or None if the driver does well."""
        raise NotImplementedError

    def advise(self, now: Situation) -> tuple[Advice, Drawing]:
        speed, asked = now.motion.speed, now.asked
        backward = asked.speed < 0 or speed < -0.05
        if backward or (asked.speed == 0 and speed < _ROLLING):
            return Advice(), Drawing()
        angle, drawing = self.angle(now)
        if angle is None or abs(angle - asked.steering) < _NOTHING:
            return Advice(), drawing
        side = "left" if angle > asked.steering else "right"
        return Advice(True, doing=f"steering {side}", steering=angle), drawing

    def widest_angle(self, now: Situation) -> float:
        """The most the wheels may turn at this speed."""
        curve = self.params.cornering / max(now.motion.speed, 0.1) ** 2
        return min(now.car.max_steering, math.atan(curve * now.car.wheelbase))


STEERING = Family("steer_assist", Steering, package=__name__)
