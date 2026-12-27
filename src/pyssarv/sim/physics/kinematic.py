"""The simplest model: wheels roll exactly where they point."""

from __future__ import annotations

import math

from pyssarv.car_specs import CarSpecs
from pyssarv.sim.physics import PHYSICS, Motion, Physics, runge_kutta


@PHYSICS.register("kinematic")
class Kinematic(Physics):
    """Never slides. True to life at low speed, too good in fast corners.

    The turning circle follows from the wheelbase and steering angle alone:
    `yaw rate = speed * tan(steering) / wheelbase`.
    """

    def move(
        self, motion: Motion, steering: float, acceleration: float, car: CarSpecs, dt: float
    ) -> Motion:
        bend = math.tan(steering) / car.wheelbase

        def rates(m: Motion) -> tuple[float, ...]:
            return (
                m.forward * math.cos(m.heading),
                m.forward * math.sin(m.heading),
                m.forward * bend,
                acceleration,
                0.0,
                0.0,
            )

        after = runge_kutta(rates, motion, dt)
        return after._replace(side=0.0, yaw_rate=after.forward * bend)
