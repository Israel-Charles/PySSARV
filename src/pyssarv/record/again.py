"""Tries a moment of a recording again, with another driver or other settings.

It repeats the recording up to that moment, so that every module remembers what it did then. From
there on, some modules have other settings, and what they do goes into a new recording.

In the simulator, everything runs again, and so the car takes another path. On a real car, what it
measured stays as it was: the new recording says what would have been decided, and not where that
would have led.
"""

from __future__ import annotations

import contextlib
import itertools
import logging
import math
import os
import time
import uuid
from collections import deque
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, NamedTuple

import numpy as np

from pyssarv.car.deadman import CAR_GAMEPAD
from pyssarv.control import PRIORITY
from pyssarv.core import Family, Inputs, ParamError, Stamped, Step
from pyssarv.core.params import shared
from pyssarv.core.timing import Schedule
from pyssarv.families import FAMILIES
from pyssarv.messages import ManualInput
from pyssarv.record import plain
from pyssarv.record.file import FLUSH_S, Meter, RunFile, memory_of, new_path
from pyssarv.record.info import BY_HAND, RecordError, RunInfo, about_here, in_words
from pyssarv.record.mcap import Chunk, Writer
from pyssarv.record.recording import Recording, Segment
from pyssarv.record.repeat import Live, Repeat, class_of
from pyssarv.record.stream import SEGMENT_S, Stream

log = logging.getLogger(__name__)

LONGEST_S = 600.0  # after the moment, if it is not the end of the recording that ends it
UNFINISHED = ".unfinished"  # the ending of a file that is not whole yet
_RUN_UP_S = 1.0  # a segment is only used from here on, since its modules begin one by one
_SETTING = ("family", "entry", "class", "outside", "params")
_TELL_S = 0.1  # between two words about the progress
_DRIVER = "driver"
_MEASURED = {"scan": "LiDAR", "telemetry": "VESC"}  # what a real car cannot do without
_PEOPLE = {*PRIORITY, CAR_GAMEPAD, "program", "hold"}  # topics with what people want


@dataclass(frozen=True)
class Other:
    """What is different in one module: its entry, some settings, or both."""

    entry: str = ""
    params: Mapping[str, Any] = field(default_factory=dict)


@dataclass
class Tried:
    """What came of it."""

    path: Path
    since: float  # where in the recording it began, s
    driven: float = 0.0  # s
    took: float = 0.0
    changes: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def try_again(
    path: str | Path,
    at: float,
    others: Mapping[str, Other] | None = None,
    alone: bool = False,
    seconds: float | None = None,
    laps: int = 0,
    name: str = "",
    folder: str | Path | None = None,
    unfinished: str | Path | None = None,
    progress: Callable[[float], None] = lambda share: None,
    families: Collection[Family] = FAMILIES,
    trusted: Collection[str] = plain.OURS,
) -> Tried:
    """Run a recording again from `at` seconds on, with other settings. Makes a new recording.

    `others` are the changes, by module. When `alone`, nobody drives by hand or changes anything
    from then on, and the driver drives. It ends where the recording ends, or after some `seconds`
    or `laps`. The file is called `unfinished` until it is whole.
    """
    path = Path(path)
    folder = Path(folder) if folder is not None else path.parent
    draft = Path(unfinished) if unfinished else folder / f"{uuid.uuid4().hex}{UNFINISHED}"
    with Recording(path, trusted) as recording:
        again = _Again(recording, at, others or {}, alone, seconds, laps, families, trusted)
        try:
            again.drive(draft, name, progress)
            target = new_path(folder, again.info, title=name.strip() or "again")
            again.finish()
            os.replace(draft, target)
        except OSError as error:
            raise RecordError(f"it cannot be written: {error}") from None
        finally:
            again.abandon()
            draft.unlink(missing_ok=True)
    again.tried.path = target
    return again.tried


def decides_only(settings: Mapping[str, Mapping[str, Any]]) -> bool:
    """Whether a real part was in use, so that other decisions do not change what is measured."""
    return any(one["outside"] and slot != CAR_GAMEPAD for slot, one in settings.items())


class _Made(NamedTuple):
    then: int  # how many values the topic had in the recording by now
    stamped: Stamped


class _Topic:
    """What a module writes now, in place of what it wrote then."""

    def __init__(self, values: list[Stamped]) -> None:
        self.then = values[-1].count if values else 0
        self.free = False  # its module steps at other times than in the recording
        self._made = deque((_Made(one.count, one) for one in values), maxlen=64)

    @property
    def latest(self) -> Stamped | None:
        return self._made[-1].stamped if self._made else None

    def at(self, then: int) -> Stamped | None:
        """What a module reads now that has read value number `then` in the recording."""
        if not self.free:
            for made in reversed(self._made):
                if made.then <= then:
                    return made.stamped
            return None
        return self.latest

    def add(self, value: Any, now: float) -> Stamped:
        last = self.latest
        stamped = Stamped(value, now, last.count + 1 if last else 1)
        self._made.append(_Made(self.then, stamped))
        return stamped


class _Done(Exception):
    """It has gone far enough. Says why, if that is not what was asked for."""


class _Played:
    """Stands in for a module that is not here."""

    def __init__(self, outputs: Collection[str]) -> None:
        self.outputs = dict.fromkeys(outputs)


class _Again(Repeat):
    def __init__(
        self,
        recording: Recording,
        at: float,
        others: Mapping[str, Other],
        alone: bool,
        seconds: float | None,
        laps: int,
        families: Collection[Family],
        trusted: Collection[str],
    ) -> None:
        start, length = recording.info.start, recording.info.end - recording.info.start
        if recording.info.unrepeatable:
            raise RecordError(f"it cannot be tried again: {recording.info.unrepeatable}")
        if not 0 <= at < length:
            raise RecordError(f"it has to begin within the recording, from 0 to {length:.1f} s")
        if seconds is not None and not 0 < seconds <= LONGEST_S:
            raise RecordError(f"it can go on for up to {LONGEST_S:g} s")
        settings = recording.settings()
        for slot in others:
            if slot not in settings:
                raise RecordError(f"there is no module called '{slot}'")
            if settings[slot]["outside"]:
                raise RecordError(f"{slot} uses something real, so it stays as it was recorded")
        first = np.searchsorted(recording.starts, start + at - _RUN_UP_S, "right") - 1
        super().__init__(recording, max(int(first), 0), families, trusted)
        self.info = RunInfo()
        self.tried = Tried(recording.path, at)
        self._at = start + at
        self._mine = dict(others)
        self._alone = alone
        self._seconds, self._laps = seconds, laps
        self._since: float | None = None  # when it left the recording
        self._until = math.inf
        self._made: dict[str, _Topic] = {}  # what the modules here write
        self._rest: dict[str, Stamped] = {}  # the latest of all other topics
        self._outputs: dict[str, tuple[str, ...]] = {}  # by module
        self._by_modules: set[str] = set()  # all of them
        self._stepped: dict[str, float] = {}  # when each module did its last step
        self._own: dict[str, Schedule] = {}  # of those that do not step as recorded
        self._failures: deque[tuple[float, str]] = deque()  # in the recording
        self._failed: set[str] = set()  # here
        self._released: Stamped | None = None
        self._presses = itertools.count(1)
        self._laps_before: int | None = None
        self._saving: _Saving | None = None
        self._told_at = 0.0

    def drive(self, draft: Path, name: str, progress: Callable[[float], None]) -> None:
        began = time.perf_counter()
        self._draft, self._name, self._progress = draft, name, progress
        try:
            for number in range(self._first, len(self._recording.starts)):
                self._segment(self._recording.segment(number))
            if self._since is None:
                raise RecordError("nothing was recorded after this moment")
            self._go_on()
        except _Done as done:
            if str(done):
                self.tried.notes.append(str(done))
        if not self._saving.steps:
            raise RecordError(
                "; ".join(self.tried.notes) or "nothing was recorded after this moment"
            )
        self._check_what_came()
        self.tried.driven = self._saving.now - self._since
        self.tried.took = time.perf_counter() - began

    def finish(self) -> None:
        self._saving.close()

    def abandon(self) -> None:
        if self._saving:
            self._saving.file.writer.abandon()

    # What the recording says, in order

    def _segment(self, segment: Segment) -> None:
        if self._since is not None and "repeating" in segment.left_out:
            raise _Done("it ends where what each module read was not recorded")
        super()._segment(segment)

    def _take(self, segment: Segment) -> None:
        super()._take(segment)
        self._outputs |= {slot: tuple(log["outputs"]) for slot, log in segment.steps}
        self._by_modules = {name for names in self._outputs.values() for name in names}
        self._failures.extend(
            (one["now"], one["text"].partition(":")[0])
            for one in segment.events
            if one["kind"] == "failed"
        )

    def _do(
        self, order: int, slot: str, now: float, read: dict[str, int], wrote: dict[str, int]
    ) -> None:
        self._tell(now)
        if self._since is None:
            if now < self._at or self._waits():
                super()._do(order, slot, now, read, wrote)
                self._stepped[slot] = now
                return
            self._leave(now)
        self._notice(read)
        self._catch_up(now)
        live = self._live.get(slot)
        if live is None:
            if slot not in self._failed:
                self._play(slot, now, read, wrote)
            return
        for name, count in wrote.items():
            if name in self._made:
                self._made[name].then = max(self._made[name].then, count)
        if slot not in self._own:
            self._work(slot, now, read)

    def _change(self, slot: str, change: dict[str, Any]) -> None:
        if self._since is None:
            super()._change(slot, change)
            return
        if self._alone or slot in self._mine:
            return
        self._catch_up(float(change["now"]))
        ran = slot in self._live
        super()._change(slot, change)
        if ran and slot not in self._live:
            why = self.result.played_back[slot]
            raise _Done(f"it ends where {slot} was changed, which cannot run again: {why}")
        setting = {name: change[name] for name in _SETTING}
        self._saving.use(slot, setting, change["now"], change["replaced"], change["handed_over"])

    def _waits(self) -> bool:
        """Whether some modules have not begun yet in this segment."""
        ready = self._live.keys() | self._never | self.result.played_back.keys()
        return bool(self._memory.keys() - ready)

    # The moment

    def _leave(self, now: float) -> None:
        self._since = now
        if self._seconds is not None:
            self._until = now + self._seconds
        elif self._laps:
            self._until = now + LONGEST_S
        if self.result.different:
            what = self.result.first
            self.tried.notes.append(f"it does not begin exactly as it was recorded: {what}")
        if self._alone:
            self._let_the_driver_drive()
        for slot, other in list(self._mine.items()):
            self._use(slot, other, now)
        if not self._live:
            raise RecordError("nothing in it can run again")
        self._check_the_rest()
        for slot, live in self._live.items():
            for name in live.module.outputs:
                found = [one for (topic, _), one in self._values.items() if topic == name]
                self._made[name] = _Topic(sorted(found, key=lambda one: one.count))
            if slot in self._own:
                self._free(slot)
        others = self._recording.types.keys() - self._made.keys()
        for name, one in self._recording.latest(others, float(np.nextafter(now, 0))).items():
            # Modules notice another map because it is another object, so there must be only one.
            known = Stamped(one.value, one.time, one.count)
            self._rest[name] = self._values.setdefault((name, one.count), known)
        if self._alone:
            self._release(now)
        self._begin_file(now)

    def _use(self, slot: str, other: Other, now: float) -> None:
        """Give a module its other settings."""
        setting, live = self._settings[slot], self._live.get(slot)
        replaced = other.entry not in ("", setting["entry"])
        if live is None and not replaced:
            why = self.result.played_back.get(slot, "it did not run then")
            raise RecordError(f"{slot} cannot run again: {why}")
        try:
            before = live.module.params if live else None
            if replaced:
                setting = setting | {"entry": other.entry}
                kind = class_of(setting, self._families, self._trusted)
                if kind.outside:
                    raise RecordError(f"{other.entry} uses something real")
                usual = kind.Params()
                for name, value in (shared(before) if before else {}).items():
                    if name in kind.Params.model_fields:
                        with contextlib.suppress(ParamError):
                            usual = usual.changed({name: value})
                params = usual.changed(other.params)
                module = kind(params)
                if live:
                    module.take_over(live.module.hand_over())
                self._live[slot] = Live(module, {})
                setting["class"] = f"{kind.__module__}:{kind.__qualname__}"
            else:
                usual, params = before, before.changed(other.params)
                live.module.params = params
                live.module.params_changed(before)
        except ParamError as error:
            raise RecordError(f"{slot}: {error}") from None
        old = self._settings[slot]
        named = [name for name, value in params if getattr(usual, name) != value]
        if replaced or named:
            after = setting["entry"], dict(params)
            self.tried.changes.append(in_words(slot, (old["entry"], old["params"]), after, named))
        self._settings = self._settings | {slot: setting | {"params": dict(params)}}
        self._never.discard(slot)
        self.result.played_back.pop(slot, None)
        if live is None:
            self._own[slot] = Schedule(now)
        elif params.rate_hz != old["params"].get("rate_hz"):
            self._own[slot] = self._schedule(slot)
            self._own[slot].forgive(now)

    def _let_the_driver_drive(self) -> None:
        self.tried.changes.append("nobody drives by hand")
        setting, mine = self._settings.get(_DRIVER), self._mine.get(_DRIVER, Other())
        if setting and setting["params"].get("mode") != "on" and "mode" not in mine.params:
            self._mine[_DRIVER] = Other(mine.entry, {**mine.params, "mode": "on"})

    def _release(self, now: float) -> None:
        """Let go of all that is held, since only what is pressed after that counts."""
        before = self._rest.get("hold")
        self._released = Stamped(False, now, before.count + 1 if before else 1)
        before = [self._rest[name].count for name in PRIORITY if name in self._rest]
        self._presses = itertools.count(max(before, default=0) + 1)
        for live in self._live.values():
            if "hold" in live.module.inputs:
                nobody = dict.fromkeys(live.module.inputs) | {"hold": self._released}
                live.module.step(Inputs(nobody, now), now)

    def _check_the_rest(self) -> None:
        """Modules that cannot run again may stay as they were, if nobody listens to them."""
        needed = {name for live in self._live.values() for name in live.module.inputs}
        for slot, why in self.result.played_back.items():
            if self._settings[slot]["outside"]:
                continue
            if needed & set(self._outputs.get(slot, ())):
                raise RecordError(f"{slot} cannot run again, and others need it: {why}")
            self.tried.notes.append(f"{slot} stays as it was recorded: {why}")

    def _check_what_came(self) -> None:
        """Without anything from a real part, standing still is not a decision."""
        if not decides_only(self._settings):
            return
        needed = {name for live in self._live.values() for name in live.module.inputs}
        silent = [
            part
            for name, part in _MEASURED.items()
            if name in needed and (name not in self._rest or self._rest[name].time < self._since)
        ]
        if silent:
            self.tried.notes.append(
                f"nothing came from the {' and the '.join(silent)} after this moment, so the driver"
                " and the assists had nothing to go by"
            )

    def _begin_file(self, now: float) -> None:
        origin, setting = self._recording.info, self._settings.get(_DRIVER)
        drives = setting is not None and setting["params"].get("mode") == "on"
        name = self._name.strip() or "; ".join(self.tried.changes) or "nothing changed"
        self.tried.since = now - origin.start
        self.info = RunInfo(
            name=name[:80],
            start=now,
            kind=origin.kind,
            map=origin.map,
            driver=setting["entry"] if drives else BY_HAND,
            origin=self._recording.path.name,
            tried_from=self.tried.since,
            changes=self.tried.changes,
            alone=self._alone,
            **about_here(),
        )
        latest = self._rest | {name: one.latest for name, one in self._made.items() if one.latest}
        self._saving = _Saving(self._draft, self.info, self._settings, latest, self._trusted)
        self._saving.begin(now, self._live.keys())

    # After the moment

    def _go_on(self) -> None:
        """Drive on after the end of the recording."""
        if self._until == math.inf:
            return
        if decides_only(self._settings):
            raise _Done("it ends where the recording ends, since nothing was measured after that")
        for slot in self._live:
            if slot not in self._own:
                self._own[slot] = self._schedule(slot)
                self._free(slot)
        self._catch_up(self._until)
        if self._laps:
            raise _Done(f"it did not get around that often in {LONGEST_S:g} s")

    def _catch_up(self, now: float) -> None:
        """Step those that do not step as recorded, up to now."""
        while self._failures and self._failures[0][0] <= now:
            _, slot = self._failures.popleft()  # it may work now
            if slot in self._live and slot not in self._own:
                self._own[slot] = Schedule(now)
                self._free(slot)
        order = list(self._settings)  # as in the runtime, for those that are due together
        while self._own:
            slot = min(self._own, key=lambda one: (round(self._own[one].due, 9), order.index(one)))
            due = self._own[slot].due
            if due > now:
                return
            self._own[slot].next(self._live[slot].module.params.rate_hz, due)
            self._work(slot, due, None)

    def _schedule(self, slot: str) -> Schedule:
        """When a module steps by itself, after its last step."""
        last = self._stepped[slot]
        schedule = Schedule(last)
        schedule.next(self._live[slot].module.params.rate_hz, last)
        return schedule

    def _free(self, slot: str) -> None:
        for name in self._live[slot].module.outputs:
            self._made[name].free = True

    def _work(self, slot: str, now: float, read: dict[str, int] | None) -> None:
        """One step of a module that runs again. `read` is what it read in the recording."""
        if now > self._until:
            raise _Done
        self._tell(now)
        live = self._live[slot]
        try:
            given = {name: self._given(name, now, read) for name in live.module.inputs}
        except RecordError as error:
            raise _Done(f"it ends where {error}") from None
        began = time.perf_counter()
        try:
            made = live.module.step(Inputs(given, now, live.seen), now) or {}
        except Exception as error:
            why = f"{type(error).__name__}: {error}"
            log.exception("'%s' stopped after an error", slot)
            self.tried.notes.append(
                f"{slot} stopped after an error at {now - self._since:.2f} s: {why}"
            )
            self._saving.failed(slot, now, why)
            self._failed.add(slot)
            self._own.pop(slot, None)
            del self._live[slot]
            return
        took = time.perf_counter() - began
        live.seen = {name: stamped.count for name, stamped in given.items() if stamped}
        self._stepped[slot] = now
        wrote = {name: self._made[name].add(value, now) for name, value in made.items()}
        self._saving.step(slot, live.module, now, took, given, wrote)
        if self._laps and "true_state" in wrote:
            self._count_laps(wrote["true_state"].value.laps)

    def _play(self, slot: str, now: float, read: dict[str, int], wrote: dict[str, int]) -> None:
        """One step of a module that stays as it was recorded."""
        if now > self._until:
            raise _Done
        given, found = dict.fromkeys(read), {}
        for name in read:
            with contextlib.suppress(RecordError):  # it was left out
                given[name] = self._given(name, now, read)
        for name, count in wrote.items():
            with contextlib.suppress(RecordError):
                found[name] = self._find(name, count)
        self._notice(wrote)
        self._saving.step(slot, _Played(self._outputs[slot]), now, 0.0, given, found)

    def _given(self, name: str, now: float, read: dict[str, int] | None) -> Stamped | None:
        """What a module reads from a topic now."""
        then = read.get(name) if read is not None else None
        made = self._made.get(name)
        if made:
            return made.latest if then is None or made.free else made.at(then)
        if self._alone and name in _PEOPLE:
            if name == "hold":
                return self._released
            if name != PRIORITY[0]:
                return None
            return Stamped(ManualInput(driver=True), now, next(self._presses))
        if then is None or self._is_left_alone(name):
            return self._rest.get(name)
        return self._find(name, then)

    def _notice(self, counts: Mapping[str, int]) -> None:
        """Remember the latest of the topics that nobody writes here."""
        for name, count in counts.items():
            if not count or name in self._made or self._is_left_alone(name):
                continue
            last = self._rest.get(name)
            if last is None or last.count < count:
                with contextlib.suppress(RecordError):
                    self._rest[name] = self._find(name, count)

    def _is_left_alone(self, name: str) -> bool:
        """Whether people or programs wrote this topic, and are left out."""
        return self._alone and name not in self._by_modules

    def _count_laps(self, laps: int) -> None:
        if self._laps_before is None:
            self._laps_before = laps
        if laps - self._laps_before >= self._laps:
            raise _Done

    def _tell(self, now: float) -> None:
        """Say how far it is."""
        clock = time.perf_counter()
        if clock - self._told_at < _TELL_S:
            return
        self._told_at = clock
        began = self._recording.starts[self._first]
        end = self._until if self._seconds is not None else self._recording.info.end
        if self._since is None and self._seconds is not None:
            end = self._at + self._seconds
        self._progress(min(max((now - began) / max(end - began, 1e-9), 0.0), 1.0))


class _Saving:
    """Writes what happens to a new recording."""

    def __init__(
        self,
        path: Path,
        info: RunInfo,
        settings: Mapping[str, dict[str, Any]],
        latest: dict[str, Stamped],
        trusted: Collection[str],
    ) -> None:
        self.file = RunFile(Writer(path, f"pyssarv {info.version}"), info)
        self.steps = 0
        self._stream = Stream(self._emit, settings, trusted)
        self._meter = Meter(settings[_DRIVER]["entry"] if _DRIVER in settings else "")
        self._latest = latest
        self._inside: set[str] = set()
        self._wanted: set[str] = set()  # modules that are to say what they remember
        self._flushed_at = 0.0

    @property
    def now(self) -> float:
        return self._stream.now

    def begin(self, now: float, inside: Collection[str]) -> None:
        """Begin a segment, with what the modules `inside` remember."""
        self._inside, self._wanted, self._flushed_at = set(inside), set(inside), now
        self._stream.now = now
        self._stream.begin(now, inside, self._latest)
        self.file.sum_up(now)

    def step(
        self,
        slot: str,
        module: Any,
        now: float,
        took: float,
        read: Mapping[str, Stamped | None],
        wrote: Mapping[str, Stamped],
    ) -> None:
        self.steps += 1
        step, memory = Step(slot, module, self.steps, now, took, read, wrote), None
        if slot in self._wanted:
            self._wanted.discard(slot)
            memory = memory_of(step)
        self._stream.step(step, memory)
        self._latest.update(wrote)
        more = self._meter.read(step)
        if more:
            self.file.tally.add(more)
        if now - self._flushed_at >= FLUSH_S:
            self._flushed_at = now
            self._stream.flush(now)
            if now - self._stream.began >= SEGMENT_S:
                self.begin(now, self._inside)

    def use(
        self, slot: str, setting: dict[str, Any], now: float, replaced: bool, handed_over: bool
    ) -> None:
        self.steps += 1
        self._stream.use(slot, setting, self.steps, now, replaced, handed_over)
        if slot == _DRIVER:
            self._meter.driver = setting["entry"]

    def failed(self, slot: str, now: float, why: str) -> None:
        self._stream.event("failed", now, text=f"{slot}: {why}")
        self._inside.discard(slot)

    def close(self) -> None:
        self._stream.flush(self.now)
        self.file.sum_up(self.now, done=True)
        self.file.writer.close()

    def _emit(self, chunk: Chunk) -> None:
        self.file.write(list(self._stream.channels.values()), [chunk])
