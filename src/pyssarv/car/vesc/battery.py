"""How full a lithium battery is, judged by its voltage.

The voltage says little between a quarter and three quarters full, so this is an estimate. It is
lower while the motor works.
"""

from __future__ import annotations

import math

import numpy as np

from pyssarv.car.vesc.settings import CELL_END

# Volts of a cell at rest, for each twentieth of its charge from empty to full
_VOLTS = (3.27, 3.61, 3.69, 3.71, 3.73, 3.75, 3.77, 3.79, 3.80, 3.82, 3.84,
          3.85, 3.87, 3.91, 3.95, 3.98, 4.02, 4.08, 4.11, 4.15, 4.20)  # fmt: skip
_MOST = 4.25  # V, no cell has more
_RESTING_A = 1.0  # below this, the voltage is close to that at rest
_AT_REST_S, _WORKING_S = 2.0, 60.0  # how fast the estimate follows


def cells_of(volts: float, cut_end: float = 0.0) -> int:
    """How many cells a battery has.

    `cut_end` is the voltage at which the VESC stops the motor. If it was set for a battery like
    this one, it tells more than the voltage does.
    """
    told = round(cut_end / CELL_END)
    if told and abs(cut_end - told * CELL_END) < 0.05 and CELL_END - 0.3 < volts / told < _MOST:
        return told
    return max(math.ceil(volts / _MOST), 1)


def charge(volts: float, cells: int) -> float:
    """From 0 when empty to 1 when full."""
    return float(np.interp(volts / cells, _VOLTS, np.linspace(0.0, 1.0, len(_VOLTS))))


class Gauge:
    """Follows the charge. It hardly moves with the dips in the voltage when the motor works."""

    def __init__(self, cells: int = 0, cut_end: float = 0.0) -> None:
        self.cells = cells
        self._cut_end = cut_end
        self._volts: float | None = None
        self._last = 0.0

    def update(self, volts: float, current: float, now: float) -> float:
        """The charge, from what the battery gives right now."""
        if self._volts is None:
            self._volts = volts
            self.cells = self.cells or cells_of(volts, self._cut_end)
        follows = _AT_REST_S if abs(current) < _RESTING_A else _WORKING_S
        self._volts += (volts - self._volts) * min(max(now - self._last, 0.0) / follows, 1.0)
        self._last = now
        return charge(self._volts, self.cells)
