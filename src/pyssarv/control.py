"""Decides who drives. Every command passes through here."""

from __future__ import annotations

import math
from typing import Any, ClassVar

from pyssarv.car_specs import CarSpecs
from pyssarv.core import Inputs, Module, ModuleParams, param, rate
from pyssarv.messages import STALE_S, ControlState, DriveCommand, ManualInput

# What a person drives with. The first one active drives, and a driver only when none is.
PRIORITY = ("gamepad", "keyboard")
_STOP = DriveCommand(0.0, 0.0)


class Control(Module):
    """Takes the first active source, and stops the car when there is none or it goes quiet."""

    inputs: ClassVar = {
        "car_specs": CarSpecs,
        "hold": bool,
        **dict.fromkeys(PRIORITY, ManualInput),
        "driver": DriveCommand,
    }
    outputs: ClassVar = {"command": DriveCommand, "control": ControlState}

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
        held = bool(inputs["hold"])
        source, command = self._choose(inputs)
        if held:
            command = _STOP
        return {"command": command, "control": ControlState(source, held)}

    def _choose(self, inputs: Inputs) -> tuple[str, DriveCommand]:
        for source in PRIORITY:
            asked = inputs[source]
            if asked and asked.active and inputs.age(source) <= STALE_S:
                return source, self._command(source, asked, inputs)
        if inputs["driver"] and inputs.age("driver") <= STALE_S:
            return "driver", inputs["driver"]
        return "none", _STOP

    def _command(self, source: str, asked: ManualInput, inputs: Inputs) -> DriveCommand:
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
