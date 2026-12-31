"""Puts a run that was tried again beside what happened, in numbers and moments."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field

import numpy as np

from pyssarv.record.again import decides_only
from pyssarv.record.recording import Recording

_TOPICS = {"true_state", "command", "control"}
_PARTED_M = 0.1  # further than this, the cars are not in the same place any more
_FEW = 3  # moments of each kind
_BETWEEN_S = 1.0  # two moments of one kind
_SHORT_S = 0.3  # an assist that pauses for less than this has not stopped
_STEERS_DEG, _DRIVES_MPS = 2.0, 0.1  # smaller differences are not worth a moment
_Table = dict[str, np.ndarray]


@dataclass(frozen=True)
class Row:
    """One number of both runs. `digits` are those worth showing."""

    name: str
    unit: str
    before: float
    now: float
    digits: int = 0


@dataclass
class Compared:
    decides_only: bool  # a real car: both took the same path, and only what they asked for differs
    seconds: float  # that both last
    rows: list[Row] = field(default_factory=list)
    moments: list[tuple[float, str]] = field(
        default_factory=list
    )  # s from the start of the new one


def compare(before: Recording, now: Recording) -> Compared:
    """What `now` did differently, from its start for as long as both last."""
    start, end = now.info.start, min(before.info.end, now.info.end)
    only = decides_only(now.settings())
    then, new = (one.tables(_TOPICS & one.types.keys(), start, end) for one in (before, now))
    found = Compared(only, end - start)
    if not all({"true_state", "command"} <= tables.keys() for tables in (then, new)):
        return found
    if not all(tables[name]["time"].size for tables in (then, new) for name in tables):
        return found
    if only:
        found.rows += _asked(then["command"], new["command"])
        found.moments += _differences(then["command"], new["command"])
        found.moments += _assist_moments(then.get("control"), new.get("control"))
    else:
        found.rows += _driven(then["true_state"], new["true_state"])
        found.moments += _parting(then["true_state"], new["true_state"])
    found.rows += _helped(then.get("control"), new.get("control"))
    found.moments = sorted((time - start, text) for time, text in found.moments)
    return found


def at(times: np.ndarray, wanted: np.ndarray) -> np.ndarray:
    """Which row of a topic was the latest at some times."""
    return np.maximum(np.searchsorted(times, wanted + 1e-6, side="right") - 1, 0)


def _asked(then: _Table, new: _Table) -> Iterator[Row]:
    speeds = [np.abs(one["speed"]) for one in (then, new)]
    yield Row("Average speed asked for", "m/s", *(float(one.mean()) for one in speeds), digits=2)
    yield Row("Top speed asked for", "m/s", *(float(one.max()) for one in speeds), digits=2)
    angles = [float(np.abs(np.degrees(one["steering"])).mean()) for one in (then, new)]
    yield Row("Average steering", "\u00b0", *angles, digits=1)


def _driven(then: _Table, new: _Table) -> Iterator[Row]:
    both = then, new
    for name, column in (("Laps", "laps"), ("Wall contacts", "contacts")):
        yield Row(name, "", *(float(np.maximum(np.diff(one[column]), 0).sum()) for one in both))
    ways = [float((np.abs(one["speed"][1:]) * np.diff(one["time"])).sum()) for one in both]
    yield Row("Distance", "m", *ways, digits=1)
    lasted = [max(float(one["time"][-1] - one["time"][0]), 1e-9) for one in both]
    average = [way / time for way, time in zip(ways, lasted, strict=True)]
    yield Row("Average speed", "m/s", *average, digits=2)
    yield Row("Top speed", "m/s", *(float(np.abs(one["speed"]).max()) for one in both), digits=2)


def _helped(then: _Table | None, new: _Table | None) -> Iterator[Row]:
    """How much of the time each assist helped."""
    if then is None or new is None:
        return
    for slot in _assists(then, new):
        shares = [100 * float(_helping(one, slot).mean()) for one in (then, new)]
        yield Row(f"{_title(slot)} helped", "%", *shares)


def _parting(then: _Table, new: _Table) -> Iterator[tuple[float, str]]:
    row = at(then["time"], new["time"])
    apart = np.hypot(*(new[f"pose.{name}"] - then[f"pose.{name}"][row] for name in "xy"))
    far = np.flatnonzero(apart > _PARTED_M)
    if far.size:
        yield float(new["time"][far[0]]), f"{100 * _PARTED_M:g} cm from where it was then"
    touched = np.flatnonzero(np.diff(then["contacts"]) > 0) + 1
    for time in then["time"][touched].tolist():
        yield time, "Then, it touched a wall here"


def _differences(then: _Table, new: _Table) -> Iterator[tuple[float, str]]:
    """Where a real car would have been told something else, the largest differences first."""
    row = at(then["time"], new["time"])
    turned = np.degrees(new["steering"] - then["steering"][row])
    for one in _peaks(new["time"], turned, _STEERS_DEG):
        way = "left" if turned[one] > 0 else "right"
        yield float(new["time"][one]), f"Steers {abs(turned[one]):.1f}\u00b0 further to the {way}"
    faster = new["speed"] - then["speed"][row]
    for one in _peaks(new["time"], faster, _DRIVES_MPS):
        word = "more" if faster[one] > 0 else "less"
        yield float(new["time"][one]), f"Asks for {abs(faster[one]):.1f} m/s {word}"


def _peaks(times: np.ndarray, values: np.ndarray, least: float) -> Iterator[int]:
    left = np.abs(values)
    for _ in range(_FEW):
        top = int(left.argmax())
        if left[top] < least:
            return
        yield top
        left[np.abs(times - times[top]) < _BETWEEN_S] = 0.0


def _assist_moments(then: _Table | None, new: _Table | None) -> Iterator[tuple[float, str]]:
    """When an assist steps in that did not then, or the other way around."""
    if then is None or new is None:
        return
    row = at(then["time"], new["time"])
    for slot in _assists(then, new):
        before, now = _helping(then, slot)[row], _helping(new, slot)
        for only, words in ((now & ~before, "steps in"), (before & ~now, "does not step in")):
            last = -np.inf
            for time in new["time"][only].tolist():
                if time - last > _SHORT_S:
                    yield time, f"{_title(slot)} {words}"
                last = time


def _assists(*tables: _Table) -> list[str]:
    return sorted({slot for one in tables for names in one["helping"].tolist() for slot in names})


def _helping(table: _Table, slot: str) -> np.ndarray:
    return np.array([slot in names for names in table["helping"].tolist()], dtype=bool)


def _title(slot: str) -> str:
    return slot.replace("_", " ").capitalize()
