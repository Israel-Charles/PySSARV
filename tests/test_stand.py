"""Real wheels on a simulated track. A pretend VESC takes the place of the real one."""

import time

import numpy as np
import pytest

from pyssarv.car.fake import FakeCar
from pyssarv.car.stand import Stand
from pyssarv.car.vesc import protocol
from pyssarv.maps import Track, TrackOptions, generate
from pyssarv.messages import DriveCommand, Pose

ORDERS = {protocol.RPM, protocol.CURRENT, protocol.BRAKE, protocol.SERVO}
OPEN = Track("open", np.ones((1600, 1600), dtype=bool), 0.05, Pose(-40.0, -40.0, 0.0))


def wait_for(condition, seconds=15.0):
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, "took too long"
        time.sleep(0.01)


@pytest.fixture
def stand():
    """Its wheels have all the room they need, wherever the simulated car is."""
    with FakeCar(OPEN, lidar_port=0, vesc_port=0) as wheels:
        sim = Stand(generate(TrackOptions(length=20.0, bends=0.0)))
        sim.runtime.slots["vesc"].tune(port=wheels.vesc.address)
        with sim.runtime:
            wait_for(lambda: sim.runtime.read("telemetry"))
            sim.wheels = wheels
            yield sim


def orders(sim):
    return ORDERS & sim.wheels.vesc.received.keys()


def drive(sim, speed, steering, until):
    """Ask for the same again and again, as long as it takes."""

    def there():
        sim.command(DriveCommand(speed, steering))
        return until()

    wait_for(there)


def far(state, start):
    return np.hypot(state.pose.x - start.x, state.pose.y - start.y)


def test_nothing_is_sent_until_it_is_let_go(stand):
    end = time.monotonic() + 0.5
    drive(stand, 1.0, 0.2, until=lambda: time.monotonic() > end)
    assert orders(stand) == set()
    assert stand.state.speed == 0
    stand.hold(False)
    wait_for(lambda: orders(stand) >= {protocol.BRAKE, protocol.SERVO})


def test_the_simulated_car_moves_as_the_wheels_turn(stand):
    stand.hold(False)
    start, wheels = stand.state.pose, stand.wheels
    # It gets as fast as its VESC may go
    drive(stand, 3.0, 0.1, until=lambda: stand.state.speed > 0.97 and wheels.state.speed > 0.97)
    assert stand.state.speed < 1.03
    assert stand.state.steering == pytest.approx(0.1, abs=0.01)
    stand.hold()
    wait_for(lambda: abs(wheels.state.speed) < 0.05 and abs(stand.state.speed) < 0.05)
    assert stand.state.contacts == 0
    assert far(stand.state, start) == pytest.approx(far(wheels.state, OPEN.start), abs=0.2)


def test_a_driver_laps_the_virtual_track(stand):
    stand.runtime.slots["vesc"].tune(top_speed=3.0)
    stand.runtime.slots["driver"].tune(mode="on")
    stand.hold(False)
    wait_for(lambda: stand.state.laps >= 1, 30)
    assert stand.state.contacts == 0
    assert stand.wheels.state.contacts == 0


def test_without_its_vesc_the_car_stands(stand):
    stand.hold(False)
    drive(stand, 1.0, 0.0, until=lambda: stand.state.speed > 0.5)
    stand.wheels.vesc.plugged = False
    drive(stand, 1.0, 0.0, until=lambda: stand.state.speed == 0)
    assert not stand.runtime.read("vesc").value.ready


def test_time_cannot_be_changed(stand):
    with pytest.raises(ValueError, match="real time"):
        stand.set_speed(2.0)
    with pytest.raises(ValueError, match="real time"):
        stand.set_speed(0.0)
    stand.set_speed(1.0)
