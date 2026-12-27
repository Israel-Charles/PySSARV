"""A model with tires that slip and run out of grip."""

from __future__ import annotations

import math

from pyssarv.car_specs import CarSpecs
from pyssarv.core import param
from pyssarv.sim.physics import PHYSICS, Motion, Physics, runge_kutta

_GRAVITY = 9.81
_SHAPE = 1.4  # how the tire force levels off with slip, and then drops
_ROLLING_BELOW, _SLIPPING_ABOVE = 0.5, 1.5  # m/s, blended in between
_SETTLE_S = 0.03


@PHYSICS.register("single_track")
class SingleTrack(Physics):
    """Slides when it corners, brakes or accelerates harder than its tires can hold.

    Each axle is one tire. Its sideways force grows with the slip angle, then levels off at the
    grip times the load on it (the "magic formula" of Pacejka). Braking and accelerating use up
    part of that grip, and shift load between the axles.

    Slip angles mean nothing at a standstill, so the wheels roll without slip at walking pace.
    """

    class Params(Physics.Params):
        grip: float = param(
            0.9, min=0.1, max=2.0, step=0.05, help="Friction between tire and floor. 0.3 is icy."
        )
        front_stiffness: float = param(
            4.7, min=1.0, max=20.0, step=0.1, unit="1/rad", help="Front force per load and slip."
        )
        rear_stiffness: float = param(
            5.5, min=1.0, max=20.0, step=0.1, unit="1/rad", help="Rear force per load and slip."
        )
        mass: float = param(3.7, min=0.5, max=20.0, step=0.1, unit="kg", help="With battery.")
        yaw_inertia: float = param(
            0.047, min=0.005, max=1.0, step=0.001, unit="kg m^2", help="Resistance to turning."
        )
        weight_forward: float = param(
            0.5, min=0.2, max=0.8, step=0.01, help="Share of the wheelbase ahead of the rear axle."
        )
        weight_height: float = param(
            0.07, min=0.0, max=0.3, step=0.01, unit="m", help="Moves load when braking."
        )

    def weight(self, car: CarSpecs) -> tuple[float, float]:
        p = self.params
        return p.weight_forward * car.wheelbase, math.sqrt(p.yaw_inertia / p.mass)

    def move(
        self, motion: Motion, steering: float, acceleration: float, car: CarSpecs, dt: float
    ) -> Motion:
        p = self.params
        to_rear = p.weight_forward * car.wheelbase  # from the center of mass
        to_front = car.wheelbase - to_rear
        most = p.grip * _GRAVITY
        acceleration = max(-most, min(most, acceleration))
        left_for_turning = math.sqrt(1.0 - (acceleration / most) ** 2)
        shift = acceleration * p.weight_height
        front_load = max(0.0, p.mass * (_GRAVITY * to_rear - shift) / car.wheelbase)
        rear_load = max(0.0, p.mass * (_GRAVITY * to_front + shift) / car.wheelbase)
        front_most = p.grip * front_load * left_for_turning
        rear_most = p.grip * rear_load * left_for_turning
        c, s = math.cos(steering), math.sin(steering)
        bend = math.tan(steering) / car.wheelbase

        def rates(m: Motion) -> tuple[float, ...]:
            front_side = m.side + car.wheelbase * m.yaw_rate
            front_force = _tire(
                front_most, p.front_stiffness, m.forward * c + front_side * s,
                front_side * c - m.forward * s,
            )  # fmt: skip
            rear_force = _tire(rear_most, p.rear_stiffness, m.forward, m.side)
            middle_side = m.side + to_rear * m.yaw_rate
            turn = (to_front * front_force * c - to_rear * rear_force) / p.yaw_inertia
            sideways = (front_force * c + rear_force) / p.mass - m.forward * m.yaw_rate
            slipping = (acceleration - front_force * s / p.mass + middle_side * m.yaw_rate,
                        sideways - to_rear * turn, turn)  # fmt: skip
            rolling = (
                acceleration,
                -m.side / _SETTLE_S,
                (m.forward * bend - m.yaw_rate) / _SETTLE_S,
            )
            fast = (abs(m.forward) - _ROLLING_BELOW) / (_SLIPPING_ABOVE - _ROLLING_BELOW)
            fast = max(0.0, min(1.0, fast))
            ch, sh = math.cos(m.heading), math.sin(m.heading)
            return (
                m.forward * ch - m.side * sh,
                m.forward * sh + m.side * ch,
                m.yaw_rate,
                *(fast * a + (1 - fast) * b for a, b in zip(slipping, rolling, strict=True)),
            )

        return runge_kutta(rates, motion, dt)


def _tire(most: float, stiffness: float, along: float, across: float) -> float:
    """Sideways force of a tire moving `along` and `across` the way it points."""
    slip = -math.atan2(across, max(abs(along), 0.1))
    return most * math.sin(_SHAPE * math.atan(stiffness / _SHAPE * slip))
