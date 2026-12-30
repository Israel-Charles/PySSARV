import math

import pytest

from pyssarv.car_specs import CarSpecs
from pyssarv.core import Inputs
from pyssarv.messages import Imu, Telemetry
from pyssarv.odometry import ODOMETRY


def telemetry(speed=0.0, steering=0.0):
    return Telemetry(speed, 0.0, steering, 0.0, 0.0, 12.0, 25.0, 25.0, "", False)


def drive(module, seconds, speed=0.0, steering=0.0, yaw_rate=None, start=0.0):
    imu = None if yaw_rate is None else Imu(yaw_rate, 0.0, 0.0, 9.8)
    for i in range(round(seconds * 100)):
        now = start + i / 100
        inputs = Inputs.of(now, telemetry=telemetry(speed, steering), imu=imu, car_specs=None)
        out = module.step(inputs, now)
    return out


@pytest.fixture
def sensored():
    return ODOMETRY.create("sensored")


def test_a_full_circle_ends_where_it_began(sensored):
    turning = 0.5
    out = drive(sensored, math.tau / turning + 0.01, speed=1.0, yaw_rate=turning)
    assert out["pose"] == pytest.approx((0, 0, 0), abs=0.02)
    half = drive(sensored, math.pi / turning, speed=1.0, yaw_rate=turning, start=20.0)
    assert half["pose"].y == pytest.approx(2 * 1.0 / turning, abs=0.1)


def test_without_an_imu_turning_comes_from_the_steering(sensored):
    out = drive(sensored, 0.1, speed=2.0, steering=0.2)
    assert out["odometry"].yaw_rate == pytest.approx(2 * math.tan(0.2) / CarSpecs().wheelbase)
    assert out["odometry"].speed == 2.0


def test_what_the_imu_is_off_by_is_taken_off(sensored):
    still = drive(sensored, 10.0, yaw_rate=0.03)
    assert still["odometry"].yaw_rate == 0
    assert still["pose"].heading == pytest.approx(0, abs=0.02)
    moving = drive(sensored, 0.1, speed=1.0, yaw_rate=0.53, start=10.0)
    assert moving["odometry"].yaw_rate == pytest.approx(0.5, abs=0.005)


def test_the_source_of_turning_can_be_chosen():
    imu_only = ODOMETRY.create("sensored", ODOMETRY.get("sensored").Params(turning_from="imu"))
    assert drive(imu_only, 0.1, speed=1.0, steering=0.2)["odometry"].yaw_rate == 0
    steering = ODOMETRY.create("sensored", ODOMETRY.get("sensored").Params(turning_from="steering"))
    assert drive(steering, 0.1, speed=1.0, yaw_rate=3.0)["odometry"].yaw_rate == 0


def test_nothing_is_said_while_the_vesc_is_quiet(sensored):
    inputs = Inputs({"telemetry": None, "imu": None, "car_specs": None}, 0.0)
    assert sensored.step(inputs, 0.0) is None
    drive(sensored, 0.1, speed=1.0)
    old = Inputs(Inputs.of(0.1, telemetry=telemetry(1.0), imu=None, car_specs=None)._latest, 0.5)
    assert sensored.step(old, 0.5) is None
