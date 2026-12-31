"""Lets a real car move only while a person holds a button."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from typing import Any, ClassVar

from pyssarv.car.gamepad import Pressed
from pyssarv.control import PRIORITY, Control
from pyssarv.core import Inputs, param
from pyssarv.messages import STALE_S, DriveCommand, ManualInput

CAR_GAMEPAD = "car_gamepad"
_STOP = DriveCommand(0.0, 0.0)


class Deadman(Control):
    """Nothing moves unless somebody holds a button, whatever the driver and the assists want.

    By hand, that is the left bumper or a driving key. The driver and programs need the right
    bumper, or H on the page. Let go, and the car stops.
    It starts stopped. Start on the car's gamepad and Release on the page let it go, B and Stop
    stop it again. After that, what was held has to be let go of once.
    """

    inputs: ClassVar = {**Control.inputs, CAR_GAMEPAD: Pressed}

    class Params(Control.Params):
        forward_speed: float = param(
            1.0, min=0.0, max=20.0, step=0.1, unit="m/s", help="At full throttle, by hand."
        )
        reverse_speed: float = param(
            0.5, min=0.0, max=20.0, step=0.1, unit="m/s", help="At full reverse, by hand."
        )

    def __init__(self, params: Any = None) -> None:
        super().__init__(params)
        self._held: bool | None = None  # None before the first step
        self._let_go = False  # nothing was held at some time since the car was released
        self._start_was_up = False

    def step(self, inputs: Inputs, now: float) -> dict[str, Any]:
        out = super().step(inputs, now)
        if out["control"].source == "none":
            out |= {"command": _STOP, "control": replace(out["control"], helping=())}
        return out

    def is_held(self, inputs: Inputs) -> bool:
        pad = self._pad(inputs)
        if self._held is None:
            self._held = True  # also if it was let go before this module was started again
        elif inputs.is_new("hold"):
            self._held = bool(inputs["hold"])
        if pad and pad.start and self._start_was_up:
            self._held = False
        if pad and pad.stop:
            self._held = True
        self._start_was_up = pad is not None and not pad.start
        anything = any(by_hand or driver for _, by_hand, driver in self._people(inputs))
        self._let_go = not self._held and (self._let_go or not anything)
        return self._held

    def choose(self, inputs: Inputs) -> tuple[str, DriveCommand]:
        if not self._let_go:
            return "none", _STOP
        people = list(self._people(inputs))
        for source, by_hand, _ in people:
            if by_hand:
                return source, self.by_hand(source, by_hand, inputs)
        if any(driver for _, _, driver in people):
            return self.by_itself(inputs)
        return "none", _STOP

    def _pad(self, inputs: Inputs) -> Pressed | None:
        """What is pressed on the car's own gamepad, if it is there."""
        return inputs[CAR_GAMEPAD] if inputs.age(CAR_GAMEPAD) <= STALE_S else None

    def _people(self, inputs: Inputs) -> Iterator[tuple[str, ManualInput | None, bool]]:
        """Who may hold something: what they ask for by hand, and whether the driver may drive."""
        pad = self._pad(inputs)
        if pad:
            by_hand = ManualInput(pad.throttle, pad.steering, True) if pad.by_hand else None
            yield CAR_GAMEPAD, by_hand, pad.driver
        for source in PRIORITY:
            asked = inputs[source]
            if asked and inputs.age(source) <= STALE_S:
                yield source, asked if asked.active else None, asked.driver
