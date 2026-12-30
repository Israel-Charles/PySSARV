"""Odometry: how the car moves, worked out from what it measures on itself.

Each file in this folder adds a way to do it.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any, ClassVar

from pyssarv.car_specs import CarSpecs
from pyssarv.core import Family, Inputs, Module, ModuleParams, rate
from pyssarv.messages import STALE_S, Imu, Odometry, Pose, Telemetry, wrap

_LONGEST_STEP_S = 0.1  # the car is not moved on for longer than this at once


class OdometryModule(Module):
    """The parts every method shares: adding up the way the car went, from where it started.

    A method provides `motion`. Nothing is written while the motor controller is quiet.
    """

    inputs: ClassVar = {"telemetry": Telemetry, "imu": Imu, "car_specs": CarSpecs}
    outputs: ClassVar = {"odometry": Odometry, "pose": Pose}

    class Params(ModuleParams):
        rate_hz: float = rate(100.0)

    def __init__(self, params: Any = None) -> None:
        super().__init__(params)
        self._pose = Pose(0.0, 0.0, 0.0)
        self._last: float | None = None

    def motion(self, telemetry: Telemetry, imu: Imu | None, car: CarSpecs, dt: float) -> Odometry:
        """The car's speed and turning now. `imu` is None when there is none."""
        raise NotImplementedError

    def hand_over(self) -> dict[str, Any]:
        return {"pose": self._pose, "last": self._last}

    def take_over(self, state: Mapping[str, Any]) -> None:
        self._pose = state.get("pose", self._pose)
        self._last = state.get("last", self._last)

    def step(self, inputs: Inputs, now: float) -> dict[str, Any] | None:
        dt = 0.0 if self._last is None else min(now - self._last, _LONGEST_STEP_S)
        self._last = now
        if inputs.age("telemetry") > STALE_S:
            return None
        imu = inputs["imu"] if inputs.age("imu") <= STALE_S else None
        moves = self.motion(inputs["telemetry"], imu, inputs["car_specs"] or CarSpecs(), dt)
        x, y, heading = self._pose
        halfway = heading + moves.yaw_rate * dt / 2
        self._pose = Pose(
            x + moves.speed * dt * math.cos(halfway),
            y + moves.speed * dt * math.sin(halfway),
            wrap(heading + moves.yaw_rate * dt),
        )
        return {"odometry": moves, "pose": self._pose}


ODOMETRY = Family("odometry", OdometryModule, package=__name__)
