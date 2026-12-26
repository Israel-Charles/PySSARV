"""A median filter: removes noise and spikes while keeping sharp edges."""

from __future__ import annotations

from collections import deque
from typing import Any, ClassVar

import numpy as np

from pyssarv.compute import kernel
from pyssarv.core import Inputs, Module, ModuleParams, param


@kernel
def median(values: np.ndarray) -> float:
    return float(np.median(values))


@median.loop
def _median_loop(values):
    ordered = np.sort(values)
    middle = ordered.size // 2
    if ordered.size % 2:
        return ordered[middle]
    return 0.5 * (ordered[middle - 1] + ordered[middle])


class MedianFilter(Module):
    """The median of the latest signal values."""

    inputs: ClassVar = {"signal": float}
    outputs: ClassVar = {"filtered": float}

    class Params(ModuleParams):
        window: int = param(9, min=1, max=500, help="How many values to use.")

    def __init__(self, params: Any = None) -> None:
        super().__init__(params)
        self._recent: deque[float] = deque(maxlen=self.params.window)
        median(np.zeros(1))  # compile now rather than during the first step

    def params_changed(self, old: Any) -> None:
        self._recent = deque(self._recent, maxlen=self.params.window)

    def step(self, inputs: Inputs, now: float) -> dict[str, float] | None:
        if not inputs.is_new("signal"):
            return None
        self._recent.append(inputs["signal"])
        return {"filtered": median(np.array(self._recent))}
