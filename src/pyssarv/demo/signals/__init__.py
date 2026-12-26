"""Signals to feed the demo. Each file in this folder adds one."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, ClassVar

import numpy as np

from pyssarv.core import Family, Inputs, Module, ModuleParams, param


class Signal(Module):
    """A repeating signal with noise. Subclasses give its shape."""

    outputs: ClassVar = {"signal": float}

    class Params(ModuleParams):
        amplitude: float = param(1.0, min=0.0, max=10.0, step=0.1, help="Highest value.")
        frequency: float = param(
            0.5, min=0.0, max=10.0, step=0.1, unit="Hz", help="Repeats per second."
        )
        noise: float = param(
            0.0, min=0.0, max=1.0, step=0.01, help="Spread of the noise, relative to amplitude."
        )
        seed: int = param(0, min=0, max=2**31 - 1, help="The same seed gives the same noise.")

    def __init__(self, params: Any = None) -> None:
        super().__init__(params)
        self._phase = 0.0  # position in the cycle, 0 to 1
        self._last: float | None = None
        self._random = np.random.default_rng(self.params.seed)

    def params_changed(self, old: Any) -> None:
        if self.params.seed != old.seed:
            self._random = np.random.default_rng(self.params.seed)

    def hand_over(self) -> dict[str, Any]:
        return {"phase": self._phase, "last": self._last}

    def take_over(self, state: Mapping[str, Any]) -> None:
        self._phase = state.get("phase", 0.0)
        self._last = state.get("last")

    def step(self, inputs: Inputs, now: float) -> dict[str, float]:
        if self._last is not None:
            self._phase = (self._phase + (now - self._last) * self.params.frequency) % 1.0
        self._last = now
        value = self.shape(self._phase) + self.params.noise * self._random.standard_normal()
        return {"signal": self.params.amplitude * value}

    def shape(self, phase: float) -> float:
        """The value at `phase`, from -1 to 1."""
        raise NotImplementedError


SIGNALS = Family("signal", Signal, package=__name__)
