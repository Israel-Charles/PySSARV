"""A real LiDAR on the page. A pretend one takes its place."""

import math
import time

import numpy as np
import pytest

from pyssarv.car.fake import FakeCar
from pyssarv.car.hokuyo.seen import Seen
from pyssarv.car.look import RINGS_M, Look
from pyssarv.maps import TrackOptions, generate
from pyssarv.messages import DriveCommand, Scan

ROOM = generate(TrackOptions(length=20.0, bends=0.0))


def wait_for(condition, seconds=15.0):
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, "took too long"
        time.sleep(0.01)


@pytest.fixture
def look():
    with FakeCar(ROOM, lidar_port=0, vesc_port=0) as car:
        sim = Look()
        sim.runtime.slots["hokuyo"].tune(address=car.lidar.address)
        with sim.runtime:
            wait_for(lambda: sim.runtime.read("scan") and sim.state)
            sim.car = car
            yield sim


def test_it_shows_what_the_real_one_sees(look):
    seen = Seen.of(look.runtime.read("scan").value)
    there = Seen.of(look.car.runtime.read("scan").value)
    assert (seen.left, seen.right) == pytest.approx((there.left, there.right), abs=0.05)
    drawing = look.runtime.read("draw_lidar").value
    assert drawing.from_car
    assert len(drawing.shapes[0].points) > 1000


def test_the_car_faces_up_and_stays_there(look):
    start = look.state.pose
    assert start == pytest.approx((0, 0, math.pi / 2), abs=1e-6)

    def steered():
        look.command(DriveCommand(2.0, 0.2))
        return abs(look.state.steering - 0.2) < 0.01

    wait_for(steered)
    assert look.runtime.read("command").value.speed == 2.0  # what it would do
    assert look.state.pose == start
    assert look.state.speed == 0


def test_the_motor_is_left_alone(look):
    assert "vesc" not in look.runtime.slots
    assert look.car.vesc.received == {}


def test_nothing_old_is_shown_when_the_lidar_is_gone(look):
    look.car.lidar.plugged = False
    wait_for(lambda: not look.runtime.read("hokuyo").value.ready)
    wait_for(lambda: not look.runtime.read("draw_lidar").value.shapes)
    look.car.lidar.plugged = True
    wait_for(lambda: look.runtime.read("hokuyo").value.ready)
    wait_for(lambda: look.runtime.read("draw_lidar").value.shapes)


def test_the_rings_are_around_the_lidar(look):
    forward = look.car_specs.lidar_forward
    for ring, radius in zip(look.runtime.read("draw_rings").value.shapes, RINGS_M, strict=True):
        assert np.hypot(ring.points[:, 0] - forward, ring.points[:, 1]) == pytest.approx(radius)


def test_time_cannot_be_changed():
    with pytest.raises(ValueError, match="only real time works with real LiDAR"):
        Look().set_speed(0.0)


def test_what_is_seen_in_a_few_numbers():
    ranges = np.full(1081, 30.0)
    ranges[540 - 5 : 540 + 6] = 4.0
    ranges[540 + 360] = 2.0
    ranges[540 - 200] = 0.5
    seen = Seen.of(Scan(ranges, -math.radians(135), math.radians(0.25), 30.0))
    assert (seen.ahead, seen.left, seen.right) == (4.0, 2.0, None)
    assert (seen.nearest, seen.nearest_at) == pytest.approx((0.5, -50.0))
    assert seen.hits == pytest.approx(13 / 1081)
