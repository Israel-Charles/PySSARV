"""For a motor with a sensor, which knows its speed from standstill on."""

from __future__ import annotations

import math
from typing import Any, Literal

from pyssarv.car_specs import CarSpecs
from pyssarv.core import param
from pyssarv.messages import Imu, Odometry, Telemetry
from pyssarv.odometry import ODOMETRY, OdometryModule

_STILL = 0.02  # m/s
_STANDS_S = 0.5  # the car has to stand this long before the IMU is corrected
_SETTLES_S = 2.0  # how fast the correction follows
_LARGEST = 0.1  # rad/s, more than any IMU is off


@ODOMETRY.register("sensored")
class Sensored(OdometryModule):
    """Speed from the motor, turning from the IMU or from the steering.

    An IMU reports a little turning while it lies still. This is measured whenever the car
    stands, and taken off.
    """

    class Params(OdometryModule.Params):
        turning_from: Literal["auto", "imu", "steering"] = param(
            "auto", help="auto uses the IMU if there is one."
        )

    def __init__(self, params: Any = None) -> None:
        super().__init__(params)
        self._off = 0.0  # what the IMU reports when the car does not turn
        self._stood = 0.0

    def motion(self, telemetry: Telemetry, imu: Imu | None, car: CarSpecs, dt: float) -> Odometry:
        speed, wanted = telemetry.speed, self.params.turning_from
        if wanted == "steering" or (wanted == "auto" and imu is None):
            return Odometry(speed, speed * math.tan(telemetry.steering) / car.wheelbase)
        if imu is None:
            return Odometry(speed, 0.0)
        self._stood = self._stood + dt if abs(speed) < _STILL else 0.0
        if self._stood > _STANDS_S and abs(imu.yaw_rate) < _LARGEST:
            self._off += (imu.yaw_rate - self._off) * min(dt / _SETTLES_S, 1.0)
        return Odometry(speed, 0.0 if self._stood > _STANDS_S else imu.yaw_rate - self._off)
