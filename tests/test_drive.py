"""The real car with everything in use. A pretend VESC, LiDAR and gamepad take their places."""

import dataclasses
import time
from types import SimpleNamespace

import pytest

from pyssarv.car import drive
from pyssarv.car.drive import Car
from pyssarv.car.fake import FakeCar
from pyssarv.car.gamepad import NOTHING, linux
from pyssarv.car.gamepad.module import Gamepad
from pyssarv.car.link import LinkError
from pyssarv.car.vesc import protocol
from pyssarv.core import ConfigStore, Inputs
from pyssarv.maps import TrackOptions, generate
from pyssarv.messages import Advice, Device, ManualInput

ORDERS = {protocol.RPM, protocol.CURRENT, protocol.BRAKE, protocol.SERVO}
TRACK = generate(TrackOptions(length=20.0, bends=0.0))


def wait_for(condition, seconds=15.0):
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, "took too long"
        time.sleep(0.01)


class Pad:
    """A gamepad that does what the test says."""

    def __init__(self):
        self.there, self.opened, self.pressed = True, 0, NOTHING
        self.found = SimpleNamespace(name="test pad", layout="standard")

    def hold(self, **what):
        self.pressed = dataclasses.replace(NOTHING, **what)

    def let_go(self):
        self.pressed = NOTHING

    def gamepads(self):
        return [self.found] if self.there else []

    def open(self, found):
        self.opened += 1
        return self

    def poll(self):
        if not self.there:
            raise LinkError("lost", "test pad is gone")
        return self.pressed

    def close(self):
        pass


@pytest.fixture
def pad(monkeypatch):
    pad = Pad()
    monkeypatch.setattr(linux, "gamepads", pad.gamepads)
    monkeypatch.setattr(linux, "Pad", pad.open)
    monkeypatch.setattr(drive, "READS_GAMEPADS", True)
    return pad


@pytest.fixture
def car(pad):
    with FakeCar(TRACK, lidar_port=0, vesc_port=0) as real:
        car = Car(pretend=(real.lidar.address, real.vesc.address))
        car.real_one, car.pad = real, pad
        with car.runtime:
            wait_for(lambda: car.runtime.read("telemetry") and car.runtime.read("scan"))
            wait_for(lambda: car.runtime.read("control") and pad.opened)
            yield car


def speed(car):
    return car.real_one.state.speed


def control(car):
    return car.runtime.read("control").value


def stands(car):
    return abs(speed(car)) < 0.05


def release(car):
    car.pad.hold(start=True)
    wait_for(lambda: not control(car).held)
    car.pad.let_go()
    wait_for(lambda: car.runtime.read("car_gamepad").value == NOTHING)
    counted = car.runtime.read("control").count
    wait_for(lambda: car.runtime.read("control").count > counted + 2)


def test_everything_the_car_needs_is_written(car):
    # The rest comes from the page and from programs
    outside = {"hold", "gamepad", "keyboard", "program"}
    unwritten = {topic for topics in car.runtime.unwritten().values() for topic in topics}
    assert unwritten <= outside | {"car_specs", "track"}


def test_nothing_is_sent_before_it_is_released(car):
    car.pad.hold(by_hand=True, throttle=1.0)
    counted = car.runtime.read("control").count
    wait_for(lambda: car.runtime.read("control").count > counted + 30)
    assert not ORDERS & car.real_one.vesc.received.keys()
    assert control(car).held


def test_it_drives_by_hand_while_the_bumper_is_held(car):
    release(car)
    assert stands(car)
    car.pad.hold(by_hand=True, throttle=1.0)
    wait_for(lambda: speed(car) > 0.9)
    assert control(car).source == "car_gamepad"
    wait_for(lambda: car.state.speed > 0.9)  # as the page shows it
    car.pad.let_go()
    wait_for(lambda: stands(car))


def test_a_driver_laps_the_track_while_the_other_bumper_is_held(car):
    car.runtime.slots["vesc"].tune(top_speed=3.0)
    car.runtime.slots["driver"].tune(mode="on", speed=3.0)
    release(car)
    car.pad.hold(driver=True)
    wait_for(lambda: car.real_one.state.laps >= 1, 30)
    assert car.real_one.state.contacts == 0
    car.pad.let_go()
    wait_for(lambda: stands(car))


def test_braking_assistance_stops_it_before_a_wall(car):
    car.runtime.slots["brake_assist"].tune(mode="on")
    release(car)
    car.pad.hold(by_hand=True, throttle=1.0)
    wait_for(lambda: speed(car) > 0.9)
    wait_for(lambda: stands(car) and "brake_assist" in control(car).helping)
    assert control(car).source == "car_gamepad"
    assert car.real_one.state.contacts == 0


def test_without_its_gamepad_it_stops_and_waits_for_a_new_press(car):
    release(car)
    car.pad.hold(by_hand=True, throttle=1.0)
    wait_for(lambda: speed(car) > 0.5)
    car.pad.there = False
    wait_for(lambda: stands(car))
    assert car.runtime.read("pad").value.problem
    opened, car.pad.there = car.pad.opened, True
    wait_for(lambda: car.pad.opened > opened)
    wait_for(lambda: car.runtime.read("pad").value.ready)
    assert "let go" in car.runtime.read("pad").value.problem
    assert stands(car)
    car.pad.let_go()
    wait_for(lambda: not car.runtime.read("pad").value.problem)
    car.pad.hold(by_hand=True, throttle=1.0)
    wait_for(lambda: speed(car) > 0.5)


def test_without_its_lidar_the_driver_stops(car):
    car.runtime.slots["driver"].tune(mode="on")
    release(car)
    car.pad.hold(driver=True)
    wait_for(lambda: speed(car) > 0.5)
    car.real_one.lidar.plugged = False
    wait_for(lambda: stands(car))


def test_the_page_drives_it_without_a_gamepad(car):
    car.pad.there = False
    car.hold(False)
    wait_for(lambda: not control(car).held)

    def forward():
        car.drive("keyboard", ManualInput(1.0, 0.0, active=True))
        return speed(car) > 0.5

    car.drive("keyboard", ManualInput())
    wait_for(forward)
    wait_for(lambda: stands(car))  # the page says nothing any more
    assert not control(car).held


def test_time_cannot_be_changed(car):
    with pytest.raises(ValueError, match="real time"):
        car.set_speed(0.0)


def test_a_vesc_that_may_be_real_is_left_alone(monkeypatch):
    monkeypatch.setattr("pyssarv.car.drive.HARDWARE", "something else")
    with FakeCar(TRACK, lidar_port=0, vesc_port=0) as real:
        car = Car(pretend=(real.lidar.address, real.vesc.address))
        car.hold(False)
        with car.runtime:
            wait_for(lambda: car.runtime.read("vesc"))
            assert "left alone" in car.runtime.read("vesc").value.problem
        assert not ORDERS & real.vesc.received.keys()


def test_its_speeds_are_kept_apart_from_those_of_the_simulator(tmp_path):
    (tmp_path / "control.toml").write_text("forward_speed = 9.0\n")
    (tmp_path / "car_control.toml").write_text("forward_speed = 0.7\n")
    car = Car(ConfigStore(tmp_path))
    assert car.runtime.slots["control"].params.forward_speed == 0.7


def test_a_gamepad_counts_once_everything_on_it_was_let_go(pad):
    module = Gamepad()
    inputs = Inputs.of()
    pad.hold(by_hand=True, throttle=0.5)
    out = module.step(inputs, 0.0)
    assert out["car_gamepad"] == NOTHING
    assert out["pad"].ready
    pad.let_go()
    assert module.step(inputs, 0.01)["pad"].problem == ""
    pad.hold(by_hand=True, throttle=0.5)
    assert module.step(inputs, 0.02)["car_gamepad"].throttle == 0.5
    pad.there = False
    lost = module.step(inputs, 0.03)
    assert lost == {"car_gamepad": NOTHING, "pad": Device(False, problem="test pad is gone")}
    assert module.step(inputs, 0.5) is None  # it looks again after a second
    assert module.step(inputs, 1.1)["pad"].problem == "none on the car's computer"


def test_advice_never_moves_it_while_nobody_holds_a_button(car):
    release(car)
    car.runtime.slots["recovery"].tune(mode="on")
    counted = car.runtime.read("control").count
    wait_for(lambda: car.runtime.read("control").count > counted + 30)
    assert isinstance(car.runtime.read("recovery").value, Advice)
    assert car.runtime.read("command").value.speed == 0
    assert protocol.RPM not in car.real_one.vesc.received
