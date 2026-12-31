"""Runs a recording again.

Every module is built with its settings, gets back what it remembered, and does the steps that
were recorded, in the same order and with the same times. It reads what the other modules write
now. Modules that use something real are left out, and so what they wrote stays as it was.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field
from typing import Any

from pyssarv import compute
from pyssarv.core import Family, Inputs, Module, ParamError, Stamped, UnknownEntry
from pyssarv.families import FAMILIES
from pyssarv.messages import Drawing
from pyssarv.record import plain
from pyssarv.record.info import RecordError, RunInfo, about_here
from pyssarv.record.recording import Recording, Segment
from pyssarv.record.stream import DRAWN_AGAIN

_KEPT = 200  # values per topic that are kept from one segment to the next


@dataclass
class Difference:
    """The first value that came out differently."""

    time: float
    slot: str
    topic: str
    recorded: str
    now: str

    def __str__(self) -> str:
        return (
            f"'{self.topic}' of {self.slot} at {self.time:.2f} s:"
            f" recorded {self.recorded}, now {self.now}"
        )


@dataclass
class Result:
    """What came of a repeat."""

    values: int = 0  # compared
    different: int = 0
    first: Difference | None = None
    driven: float = 0.0  # s
    took: float = 0.0
    played_back: dict[str, str] = field(default_factory=dict)  # modules left out, and why
    notes: list[str] = field(default_factory=list)

    @property
    def identical(self) -> bool:
        return self.values > 0 and not self.different


class _Missing(RecordError):
    """A value is not in the recording."""


@dataclass
class Live:
    """A module that runs again."""

    module: Module
    seen: dict[str, int]  # what it had read at its last step


class Repeat:
    """Runs a recording again from the start of one of its segments."""

    def __init__(
        self,
        recording: Recording,
        segment: int = 0,
        families: Collection[Family] = FAMILIES,
        trusted: Collection[str] = plain.OURS,
    ) -> None:
        self.result = Result()
        self._recording = recording
        self._first = segment
        self._families = {family.name: family for family in families}
        self._trusted = frozenset(trusted) | plain.OURS
        self._settings: dict[str, dict[str, Any]] = {}
        self._never: set[str] = set()  # modules that cannot run again at all
        self._live: dict[str, Live] = {}
        self._values: dict[tuple[str, int], Stamped] = {}  # read from the file or made now
        self._stored: Mapping[tuple[str, int], tuple[str, bytes]] = {}
        self._times: dict[tuple[str, int], float] = {}
        self._memory: Mapping[str, tuple[int, bytes]] = {}

    def run(self, progress: Callable[[float], None] = lambda share: None) -> Result:
        """Do it all, and compare every value with the recording."""
        if self._recording.info.unrepeatable:
            raise RecordError(f"it cannot be repeated: {self._recording.info.unrepeatable}")
        began = time.perf_counter()
        count = len(self._recording.starts)
        if self._first >= count:
            raise RecordError("nothing was recorded")
        for number in range(self._first, count):
            self._segment(self._recording.segment(number))
            progress((number + 1 - self._first) / (count - self._first))
        self.result.took = time.perf_counter() - began
        if self.result.different:
            self.result.notes += _elsewhere(self._recording.info)
        if not self.result.values:
            why = "; ".join(f"{slot}: {why}" for slot, why in self.result.played_back.items())
            raise RecordError(f"nothing in it can be repeated ({why or 'it is too short'})")
        return self.result

    def _segment(self, segment: Segment) -> None:
        if not self._live:
            self._settings = segment.settings
            for slot, setting in self._settings.items():
                if setting["outside"]:
                    self._never_runs(slot, "it uses something real")
        if "repeating" in segment.left_out:
            self._live.clear()
            self._values.clear()
            note = "a part was skipped, since what each module read and remembered was left out"
            if note not in self.result.notes:
                self.result.notes.append(note)
            return
        self._take(segment)
        for order, slot, what, row in in_order(segment):
            if row < 0:
                self._change(slot, what)
            else:
                self._do(order, slot, *self._told(what, row))
        for slot, _ in segment.steps:
            if slot not in self._live and slot not in self.result.played_back:
                self.result.played_back[slot] = "what it remembered was not recorded"
        if segment.steps:
            self.result.driven += float(max(log["now"][-1] for _, log in segment.steps)) - float(
                min(log["now"][0] for _, log in segment.steps)
            )
        self._forget()

    def _take(self, segment: Segment) -> None:
        """Read from this segment from now on."""
        self._stored, self._memory = segment.values, segment.memory
        self._times |= segment.times

    def _told(self, log: dict[str, Any], row: int) -> tuple[float, dict[str, int], dict[str, int]]:
        """When a step was, and the counts of what it read and wrote."""
        now = float(log["now"][row])
        read = dict(zip(log["inputs"], log["read"][row].tolist(), strict=True))
        wrote = {
            name: count
            for name, count in zip(log["outputs"], log["wrote"][row].tolist(), strict=True)
            if count
        }
        for name, count in wrote.items():
            self._times[name, count] = now
        return now, read, wrote

    def _do(
        self, order: int, slot: str, now: float, read: dict[str, int], wrote: dict[str, int]
    ) -> None:
        live = self._live.get(slot)
        if live:
            self._step(slot, live, now, read, wrote)
        elif slot in self._memory and self._memory[slot][0] == order & 0xFFFFFFFF:
            self._revive(slot, self._memory[slot][1], read)

    def _step(
        self, slot: str, live: Live, now: float, read: dict[str, int], wrote: dict[str, int]
    ) -> None:
        try:
            given = {name: self._find(name, count) for name, count in read.items()}
        except RecordError as error:  # it may be recorded again later
            self.result.played_back[slot] = str(error)
            del self._live[slot]
            return
        try:
            made = live.module.step(Inputs(given, now, live.seen), now) or {}
        except Exception as error:
            self._differs(slot, "", now, "a step", f"{type(error).__name__}: {error}")
            self._never_runs(slot, "it stopped after an error")
            return
        live.seen = {name: count for name, count in read.items() if count}
        for name, count in wrote.items():
            if name in made:
                self._values[name, count] = Stamped(made[name], now, count)
                self._compare(slot, name, count, now, made[name])
            else:
                self._differs(slot, name, now, "a value", "nothing")
        for name in made.keys() - wrote.keys():
            self._differs(slot, name, now, "nothing", "a value")

    def _compare(self, slot: str, topic: str, count: int, now: float, value: Any) -> None:
        recorded = self._stored.get((topic, count))
        if recorded is None or topic in DRAWN_AGAIN:
            return
        self.result.values += 1
        again = plain.dump(value, exact=type(value) is not Drawing, trusted=self._trusted)
        if again != recorded:
            self._differs(slot, topic, now, *_first_change(recorded, again))

    def _differs(self, slot: str, topic: str, now: float, recorded: str, again: str) -> None:
        self.result.different += 1
        if self.result.first is None:
            self.result.first = Difference(now, slot, topic, recorded, again)

    def _find(self, topic: str, count: int) -> Stamped | None:
        """A value as the modules see it now, or as it was recorded if no module makes it."""
        if not count:
            return None
        key = topic, count
        if key not in self._values:
            if key not in self._stored or key not in self._times:
                raise _Missing(f"'{topic}' was not recorded all the time")
            try:
                value = plain.load(*self._stored[key], self._trusted)
            except plain.PlainError as error:
                raise RecordError(f"'{topic}' {error}") from None
            self._values[key] = Stamped(value, self._times[key], count)
        return self._values[key]

    def _revive(self, slot: str, memory: bytes, read: dict[str, int]) -> None:
        """Build a module and give it back what it remembered after this step."""
        if slot in self._never:
            return
        try:
            module = self._build(slot)
            found, left = plain.load_memory(
                memory, lambda topic, count: self._find(topic, count).value, self._trusted
            )
        except _Missing as error:
            self.result.played_back[slot] = str(error)
            return
        except (RecordError, plain.PlainError) as error:
            self._never_runs(slot, str(error))
            return
        if left:
            self.result.notes.append(f"{slot} starts without its {', '.join(left)}")
        vars(module).update(found)
        self._live[slot] = Live(module, {name: count for name, count in read.items() if count})

    def _build(self, slot: str) -> Module:
        setting = self._settings[slot]
        kind = class_of(setting, self._families, self._trusted)
        if kind.outside:  # whatever the file says
            raise RecordError("it uses something real")
        known = {
            name: value
            for name, value in setting["params"].items()
            if name in kind.Params.model_fields
        }
        for name in setting["params"].keys() - known.keys():
            self.result.notes.append(f"{slot} has no setting '{name}' any more")
        try:
            return kind(kind.Params.checked(known))
        except ParamError as error:
            raise RecordError(str(error)) from None

    def _change(self, slot: str, change: dict[str, Any]) -> None:
        self._settings = self._settings | {slot: change}
        live = self._live.get(slot)
        if live is None:
            return
        try:
            module = self._build(slot)
        except RecordError as error:
            self._never_runs(slot, str(error))
            return
        if not change["replaced"]:
            before, live.module.params = live.module.params, module.params
            live.module.params_changed(before)
            return
        if change["handed_over"]:
            module.take_over(live.module.hand_over())
        self._live[slot] = Live(module, {})

    def _never_runs(self, slot: str, why: str) -> None:
        self._never.add(slot)
        self.result.played_back[slot] = why
        self._live.pop(slot, None)

    def _forget(self) -> None:
        """Drop what no module will read again."""
        latest: dict[str, int] = {}
        for topic, count in self._values:
            latest[topic] = max(latest.get(topic, 0), count)
        for kept in (self._values, self._times):
            for topic, count in [key for key in kept if key[1] < latest.get(key[0], 0) - _KEPT]:
                del kept[topic, count]


def class_of(
    setting: Mapping[str, Any],
    families: Mapping[str, Family],
    trusted: Collection[str] = plain.OURS,
) -> type[Module]:
    """The class of a recorded module, from its family or by its name."""
    family = families.get(setting["family"])
    try:
        if family:
            return family.get(setting["entry"])
        kind = plain.find_class(setting["class"], trusted)
    except (UnknownEntry, plain.PlainError) as error:
        raise RecordError(str(error)) from None
    if not issubclass(kind, Module):
        raise RecordError(f"{setting['class']} is not a module")
    return kind


def in_order(segment: Segment) -> list[tuple[int, str, dict[str, Any], int]]:
    """All that happened: its number, the module, and a log with the row, or a change with -1."""
    steps = [
        (order, slot, log, row)
        for slot, log in segment.steps
        for row, order in enumerate(log["order"].tolist())
    ]
    changes = [
        (one["order"], one["slot"], one, -1) for one in segment.events if one["kind"] == "change"
    ]
    return sorted(steps + changes, key=lambda one: one[0])


def use_same_backend(info: RunInfo) -> None:
    """Compute with what was used for the recording, if it is here. The last digits depend on it."""
    if info.backend == "numpy" or not compute.numba_problem():
        compute.use_backend(info.backend)


def _elsewhere(info: RunInfo) -> list[str]:
    """What was different when it was recorded, since that can change the last digits."""
    here = about_here()
    return [
        f"recorded with {name} {getattr(info, name)}, and this is {value}"
        for name, value in here.items()
        if getattr(info, name) != value
    ]


def _first_change(recorded: tuple[str, bytes], again: tuple[str, bytes]) -> tuple[str, str]:
    """Where two values differ, in a few characters."""
    if plain.JSON in (recorded[0], again[0]) and recorded[0] == again[0]:
        then, now = json.loads(recorded[1]), json.loads(again[1])
        for name in then.keys() & now.keys():
            if then[name] != now[name]:
                return f"{name} = {_short(then[name])}", f"{_short(now[name])}"
    return "other numbers", "these"


def _short(value: Any) -> str:
    if isinstance(value, dict):
        value = {name: one for name, one in value.items() if name != "~"}
    text = json.dumps(value)
    return text if len(text) < 60 else text[:57] + "..."
