"""Decides who drives. Every command passes through here."""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from typing import Any, ClassVar

from pyssarv.car_specs import CarSpecs
from pyssarv.core import Inputs, Module, ModuleParams, param, rate
from pyssarv.messages import STALE_S, Advice, ControlState, DriveCommand, ManualInput

# What a person drives with. The first one active drives.
PRIORITY = ("gamepad", "keyboard")
# The topics that drive when no person does: a program from outside, or else one of the drivers.
AUTONOMY = ("program", "driver")
# The topics with advice for whoever drives. Of two with the same priority, the later one wins.
ASSISTS = ("steer_assist", "brake_assist", "recovery")
_STOP = DriveCommand(0.0, 0.0)


class Control(Module):
    """Takes the first active driver, and applies what the assists advise.

    The car stops when nobody drives or the driver goes quiet. Advice that is too old is left out.
    """

    inputs: ClassVar = {
        "car_specs": CarSpecs,
        "hold": bool,
        **dict.fromkeys(PRIORITY, ManualInput),
        **dict.fromkeys(AUTONOMY, DriveCommand),
        **dict.fromkeys(ASSISTS, Advice),
    }
    outputs: ClassVar = {"asked": DriveCommand, "command": DriveCommand, "control": ControlState}

    class Params(ModuleParams):
        rate_hz: float = rate(100.0)
        forward_speed: float = param(
            3.0, min=0.0, max=20.0, step=0.1, unit="m/s", help="At full throttle, by hand."
        )
        reverse_speed: float = param(
            1.5, min=0.0, max=20.0, step=0.1, unit="m/s", help="At full reverse, by hand."
        )
        keyboard_steering: float = param(
            0.7, min=0.1, max=1.0, step=0.05, help="Share of the full angle that a key asks for."
        )
        gamepad_curve: float = param(
            1.5, min=1.0, max=3.0, step=0.1, help="Above 1, the stick is gentler near its middle."
        )

    def step(self, inputs: Inputs, now: float) -> dict[str, Any]:
        held = self.is_held(inputs)
        source, asked = self.choose(inputs)
        if held:
            asked = _STOP
        acting = {}
        for name in ASSISTS:
            advice = inputs[name]
            if advice and advice.acting and inputs.age(name) <= STALE_S and not held:
                acting[name] = advice
        return {
            "asked": asked,
            "command": merge(asked, acting.values()),
            "control": ControlState(
                source,
                held,
                helping=_helping(acting),
                showing=tuple(name for name, one in acting.items() if one.strength == 0),
            ),
        }

    def is_held(self, inputs: Inputs) -> bool:
        """Whether the car has to stand still."""
        return bool(inputs["hold"])

    def choose(self, inputs: Inputs) -> tuple[str, DriveCommand]:
        """Who drives now, and what they ask for."""
        for source in PRIORITY:
            asked = inputs[source]
            if asked and asked.active and inputs.age(source) <= STALE_S:
                return source, self.by_hand(source, asked, inputs)
        return self.by_itself(inputs)

    def by_itself(self, inputs: Inputs) -> tuple[str, DriveCommand]:
        """What a program or the driver asks for."""
        for source in AUTONOMY:
            if inputs[source] and inputs.age(source) <= STALE_S:
                return source, inputs[source]
        return "none", _STOP

    def by_hand(self, source: str, asked: ManualInput, inputs: Inputs) -> DriveCommand:
        """Turn what a person asks for into a speed and an angle."""
        car = inputs["car_specs"] or CarSpecs()
        full = self.params.forward_speed if asked.throttle > 0 else self.params.reverse_speed
        steering = asked.steering
        if source == "keyboard":
            steering *= self.params.keyboard_steering
        else:
            steering = math.copysign(abs(steering) ** self.params.gamepad_curve, steering)
        return DriveCommand(
            speed=asked.throttle * min(full, car.max_speed), steering=steering * car.max_steering
        )


def _helping(acting: Mapping[str, Advice]) -> tuple[str, ...]:
    """Those that change the command, without the ones that a higher one covers completely."""
    helping = []
    for name, one in sorted(acting.items(), key=lambda item: item[1].priority):
        if one.strength == 1 and one.speed is not None and one.steering is not None:
            helping.clear()
        if one.strength > 0:
            helping.append(name)
    return tuple(helping)


def merge(asked: DriveCommand, advice: Iterable[Advice]) -> DriveCommand:
    """Lay advice over a command like layers, with the highest priority last."""
    speed, steering = asked.speed, asked.steering
    for one in sorted(advice, key=lambda one: one.priority):
        if one.speed is not None:
            speed += one.strength * (one.speed - speed)
        speed += one.strength * (max(-one.fastest_back, min(one.fastest, speed)) - speed)
        if one.steering is not None:
            steering += one.strength * (one.steering - steering)
    return DriveCommand(speed, steering)
