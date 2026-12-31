"""Reads the gamepad on the car's own computer while the car drives."""

from __future__ import annotations

import math
from typing import Any, ClassVar

from pyssarv.car.gamepad import NOTHING, Pressed, linux
from pyssarv.car.link import LinkError
from pyssarv.core import Inputs, Module, ModuleParams, rate
from pyssarv.messages import Device

_RETRY_S = 1.0


class Gamepad(Module):
    """Takes the first gamepad that it knows, and looks for it again when it is gone.

    Nothing counts as pressed while it is gone. After it was found, its bumpers and triggers have
    to be let go of once before they count.
    """

    outputs: ClassVar = {"car_gamepad": Pressed, "pad": Device}
    outside = True

    class Params(ModuleParams):
        rate_hz: float = rate(100.0)

    def __init__(self, params: Any = None) -> None:
        super().__init__(params)
        self._pad: linux.Pad | None = None
        self._retry_at = -math.inf
        self._let_go = False

    def step(self, inputs: Inputs, now: float) -> dict[str, Any] | None:
        try:
            if self._pad is None:
                if now < self._retry_at:
                    return None
                self._pad, self._let_go = _open(), False
            pressed = self._pad.poll()
        except LinkError as error:
            self.close()
            self._retry_at = now + _RETRY_S
            return {"car_gamepad": NOTHING, "pad": Device(False, problem=str(error))}
        problem = ""
        if not self._let_go:
            held = pressed.by_hand or pressed.driver or pressed.start or pressed.throttle
            self._let_go = not held
            if held:
                problem = "let go of everything on it once, or move its sticks if it lies still"
                pressed = NOTHING
        return {"car_gamepad": pressed, "pad": Device(True, self._pad.found.name, problem)}

    def close(self) -> None:
        if self._pad:
            self._pad.close()
        self._pad = None


def _open() -> linux.Pad:
    found = linux.gamepads()
    if not found:
        raise LinkError("missing", "none on the car's computer")
    return linux.Pad(next((one for one in found if one.layout), found[0]))
