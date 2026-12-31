"""A real car only moves while somebody holds a button."""

import pytest

from pyssarv.car.deadman import Deadman
from pyssarv.car.gamepad import NOTHING, Pressed
from pyssarv.car_specs import CarSpecs
from pyssarv.core import Runtime
from pyssarv.messages import Advice, DriveCommand, ManualInput

BY_HAND = Pressed(1.0, 0.0, by_hand=True, driver=False, stop=False, start=False)
DRIVER = Pressed(0.0, 0.0, by_hand=False, driver=True, stop=False, start=False)
START = Pressed(0.0, 0.0, by_hand=False, driver=False, stop=False, start=True)
STOP = Pressed(1.0, 0.0, by_hand=True, driver=False, stop=True, start=False)


class Hands:
    """What people do, and what the car is told because of it."""

    def __init__(self):
        self.runtime = Runtime()
        self.runtime.add("control", Deadman)
        self.runtime.publish("car_specs", CarSpecs())

    def do(self, seconds=0.05, **topics):
        """Keep this up for a while. Returns the last speed, and who drives."""
        for _ in range(round(seconds / 0.05)):
            for name, value in topics.items():
                self.runtime.publish(name, value)
            self.runtime.advance(0.05)
        return self.told()

    def told(self):
        read = self.runtime.read
        return read("command").value.speed, read("control").value.source

    def hold(self, held):
        self.runtime.publish("hold", held)

    @property
    def held(self):
        return self.runtime.read("control").value.held


STANDS = (0.0, "none")


@pytest.fixture
def hands():
    return Hands()


@pytest.fixture
def ready(hands):
    """It was released, and nothing is held."""
    hands.do()
    hands.hold(False)
    hands.do(car_gamepad=NOTHING)
    assert not hands.held
    return hands


def test_it_starts_stopped_even_if_it_was_released_before(hands):
    hands.hold(False)
    assert hands.do(car_gamepad=BY_HAND) == STANDS
    assert hands.held


def test_start_on_the_gamepad_releases_it(hands):
    hands.do(car_gamepad=NOTHING)
    hands.do(car_gamepad=START)
    assert not hands.held
    hands.do(car_gamepad=NOTHING)
    assert hands.do(car_gamepad=BY_HAND) == (1.0, "car_gamepad")


def test_start_has_to_be_pressed_not_just_held(hands):
    hands.do(car_gamepad=START)
    assert hands.held


def test_what_was_held_while_it_was_released_does_not_count(hands):
    hands.do(car_gamepad=BY_HAND)
    hands.hold(False)
    assert hands.do(0.5, car_gamepad=BY_HAND) == STANDS
    hands.do(car_gamepad=NOTHING)
    assert hands.do(car_gamepad=BY_HAND) == (1.0, "car_gamepad")


def test_letting_go_stops_it(ready):
    assert ready.do(car_gamepad=BY_HAND) == (1.0, "car_gamepad")
    assert ready.do(car_gamepad=NOTHING) == STANDS


def test_a_gamepad_that_goes_quiet_stops_it(ready):
    ready.do(car_gamepad=BY_HAND)
    assert ready.do(0.2) == (1.0, "car_gamepad")
    assert ready.do(0.1) == STANDS


def test_the_stop_button_keeps_it_stopped(ready):
    ready.do(car_gamepad=BY_HAND)
    assert ready.do(car_gamepad=STOP) == STANDS
    ready.do(car_gamepad=NOTHING)
    assert ready.do(car_gamepad=BY_HAND) == STANDS
    assert ready.held


def test_the_driver_needs_somebody_who_holds_a_button(ready):
    wants = DriveCommand(0.8, 0.1)
    assert ready.do(driver=wants, car_gamepad=NOTHING) == STANDS
    assert ready.do(driver=wants, car_gamepad=DRIVER) == (0.8, "driver")
    assert ready.do(driver=wants, car_gamepad=NOTHING) == STANDS
    held = ManualInput(driver=True)
    assert ready.do(driver=wants, keyboard=held) == (0.8, "driver")
    assert ready.do(program=wants, driver=wants, keyboard=held) == (0.8, "program")
    assert ready.do(0.3, driver=wants) == STANDS  # the page is gone


def test_a_person_wins_over_the_driver(ready):
    wants = DriveCommand(0.8, 0.0)
    back = ManualInput(-1.0, 0.0, active=True, driver=True)
    assert ready.do(driver=wants, car_gamepad=DRIVER, keyboard=back) == (-0.5, "keyboard")
    assert ready.do(driver=wants, car_gamepad=BY_HAND, keyboard=back) == (1.0, "car_gamepad")


def test_an_assist_cannot_move_it_alone(ready):
    backs_up = Advice(True, doing="backing up", speed=-0.5, steering=0.0)
    assert ready.do(recovery=backs_up, car_gamepad=NOTHING) == STANDS
    assert ready.runtime.read("control").value.helping == ()
    assert ready.do(recovery=backs_up, car_gamepad=DRIVER, driver=DriveCommand(1.0, 0.0)) == (
        -0.5,
        "driver",
    )
    assert ready.runtime.read("control").value.helping == ("recovery",)
