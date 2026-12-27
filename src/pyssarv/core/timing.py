"""When a module runs next, and how well it keeps to it."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

_WINDOW = 512  # steps kept for the statistics
_RATE_WINDOW_S = 2.0
_SPREAD_WINDOW_S = 5.0


class Schedule:
    """Due times on a fixed grid, so one late step does not delay the ones after it."""

    def __init__(self, start: float) -> None:
        self.due = start
        self.skipped = 0
        self._origin = start
        self._ticks = 0
        self._rate_hz: float | None = None

    def next(self, rate_hz: float, now: float) -> float:
        """Move to the next due time. Steps missed by a whole period are skipped."""
        if rate_hz != self._rate_hz:
            self._origin, self._ticks, self._rate_hz = self.due, 0, rate_hz
        self._ticks += 1
        behind = int((now - self._origin) * rate_hz) - self._ticks
        if behind > 0:
            self._ticks += behind
            self.skipped += behind
        self.due = self._origin + self._ticks / rate_hz
        return self.due

    def forgive(self, now: float) -> None:
        """Drop any lateness, so that nothing is due before `now`."""
        if self.due < now:
            self.due = self._origin = now
            self._ticks = 0


@dataclass(frozen=True)
class Spread:
    """Typical, 99th percentile and worst value, in milliseconds."""

    median: float = 0.0
    p99: float = 0.0
    max: float = 0.0

    @classmethod
    def of(cls, seconds: np.ndarray) -> Spread:
        if seconds.size == 0:
            return cls()
        median, p99, worst = np.percentile(seconds, (50, 99, 100)) * 1e3
        return cls(float(median), float(p99), float(worst))


class Timing:
    """Start, lateness and duration of the latest steps."""

    def __init__(self) -> None:
        self.steps = 0
        self._rows = np.zeros((_WINDOW, 3))

    def record(self, start: float, late: float, duration: float) -> None:
        self._rows[self.steps % _WINDOW] = start, late, duration
        self.steps += 1

    def since(self, time: float) -> list[tuple[float, float]]:
        """Start and duration of the steps after `time`, oldest first."""
        rows = self._rows[: min(self.steps, _WINDOW)].copy()
        rows = rows[rows[:, 0] > time]
        return [(float(row[0]), float(row[2])) for row in rows[np.argsort(rows[:, 0])]]

    def summary(self, now: float, target_hz: float) -> tuple[float, Spread, Spread, float]:
        """Measured rate in Hz, lateness, time per step, and share of the time spent working."""
        rows = self._rows[: min(self.steps, _WINDOW)].copy()
        window = max(_RATE_WINDOW_S, 4.0 / target_hz)
        recent = rows[rows[:, 0] > now - window]
        starts = recent[:, 0]
        span = np.ptp(starts) if starts.size > 1 else 0.0
        rate = float((starts.size - 1) / span) if span > 0 else 0.0
        load = rate * float(recent[:, 2].mean()) if rate else 0.0
        rows = rows[rows[:, 0] > now - max(_SPREAD_WINDOW_S, window)]
        return rate, Spread.of(rows[:, 1]), Spread.of(rows[:, 2]), load
