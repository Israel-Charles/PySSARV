"""The software of a real car, driving a simulated one through its VESC and LiDAR."""

import time

import pytest

from pyssarv.car.check.computer import build
from pyssarv.car.fake import FakeCar
from pyssarv.car.hokuyo.scanner import Scanner
from pyssarv.car.link import LinkError
from pyssarv.car.vesc import protocol
from pyssarv.car.vesc.board import Board
from pyssarv.maps import TrackOptions, generate

SPEED = 3.0
TRACK = generate(TrackOptions(length=20.0, bends=0.0))


def wait_for(condition, seconds=15.0):
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, "took too long"
        time.sleep(0.01)


@pytest.fixture(scope="module")
def fake():
    with FakeCar(TRACK, lidar_port=0, vesc_port=0) as fake:
        yield fake


@pytest.fixture(scope="module")
def car(fake):
    with build(fake.lidar.address, fake.vesc.address, SPEED) as car:
        yield car


@pytest.fixture
def driving(fake, car):
    """The car, once it drives."""
    wait_for(lambda: fake.state and fake.state.speed > 0.5 * SPEED)
    return car


def standing(fake):
    return abs(fake.state.speed) < 0.05


def test_it_drives_a_lap_without_touching_a_wall(fake, driving):
    wait_for(lambda: fake.state.laps >= 1)
    assert fake.state.contacts == 0
    odometry, telemetry = driving.read("odometry").value, driving.read("telemetry").value
    assert odometry.speed == pytest.approx(fake.state.speed, abs=0.5)
    assert telemetry.distance > 18
    assert telemetry.fault == ""
    assert not telemetry.timed_out
    assert driving.read("vesc").value.about == "VESC PySSARV fake with firmware 6.06"
    assert driving.unwritten() == {
        "control": ["hold", "gamepad", "keyboard", "program", "steer_assist", "brake_assist",
                    "recovery"],
        "vesc": ["hold"],
    }  # fmt: skip


def test_without_its_lidar_it_stops_and_goes_on_when_it_is_back(fake, driving):
    fake.lidar.plugged = False
    wait_for(lambda: standing(fake))
    assert not driving.read("hokuyo").value.ready
    fake.lidar.plugged = True
    wait_for(lambda: fake.state.speed > 1.0)


def test_with_its_lidar_covered_it_stops(fake, driving):
    fake.lidar.covered = True
    wait_for(lambda: standing(fake))
    assert (
        driving.read("hokuyo").value.problem == "covered: 100% of its beams end right at the LiDAR"
    )
    fake.lidar.covered = False
    wait_for(lambda: fake.state.speed > 1.0)


def test_without_its_vesc_the_vesc_stops_it(fake, driving):
    fake.vesc.plugged = False
    wait_for(lambda: standing(fake))
    assert not driving.read("vesc").value.ready
    fake.vesc.plugged = True
    wait_for(lambda: fake.state.speed > 1.0)


def test_a_fault_is_reported(fake, driving):
    fake.vesc.fault = 2
    wait_for(lambda: driving.read("telemetry").value.fault == "under voltage")
    assert driving.read("vesc").value.problem == "under voltage"
    fake.vesc.fault = 0
    wait_for(lambda: driving.read("vesc").value.problem == "")


def test_another_program_gets_no_answer(fake, driving):
    with pytest.raises(LinkError, match="nothing answers"):
        Board(fake.vesc.address)
    scanner = Scanner(fake.lidar.address)
    with pytest.raises(LinkError, match="says nothing"):
        wait_for(lambda: scanner.poll(0.1) is not None)
    scanner.close()


def test_it_stops_when_the_program_ends():
    with FakeCar(TRACK, lidar_port=0, vesc_port=0) as fake:
        with build(fake.lidar.address, fake.vesc.address, 1.5):
            wait_for(lambda: fake.state and fake.state.speed > 1.0)
        assert fake.state.speed < 0.3
        wait_for(lambda: standing(fake))
        assert fake.state.contacts == 0


def test_the_vesc_brakes_when_the_program_goes_silent():
    with FakeCar(TRACK, lidar_port=0, vesc_port=0) as fake:
        board, end = Board(fake.vesc.address), time.monotonic() + 10
        while not fake.state or fake.state.speed < 1.0:
            assert time.monotonic() < end
            board.ask(protocol.VALUES, orders=[protocol.rpm(1.5 * 4600)])
            time.sleep(0.01)
        wait_for(lambda: standing(fake), 5)
        assert protocol.values(board.ask(protocol.VALUES)[protocol.VALUES]).timed_out
        board.close()


def test_reading_alone_never_moves_it():
    with FakeCar(TRACK, lidar_port=0, vesc_port=0) as fake:
        car = build(fake.lidar.address, fake.vesc.address, SPEED)
        car.pause("control")
        with car:
            wait_for(lambda: car.read("odometry") and car.read("scan"))
            time.sleep(0.5)
        questions = {protocol.FIRMWARE, protocol.VALUES, protocol.IMU}
        questions |= {protocol.MOTOR_SETTINGS, protocol.APP_SETTINGS}
        assert set(fake.vesc.received) == questions
        assert fake.state.speed == 0
