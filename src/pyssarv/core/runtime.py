"""Runs modules, either live in threads or stepped as fast as possible."""

from __future__ import annotations

import gc
import itertools
import logging
import sys
import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, NamedTuple

from pyssarv.core.config import ConfigStore
from pyssarv.core.family import Family
from pyssarv.core.module import Module
from pyssarv.core.params import Params
from pyssarv.core.slot import Slot, close
from pyssarv.core.timing import Schedule, Spread, Timing
from pyssarv.core.topic import Bus, Inputs, Stamped, Topic, WiringError

log = logging.getLogger(__name__)

# How often Python lets another thread run. The default of 5 ms makes a 100 Hz loop late as
# soon as another thread is busy. Windows counts in whole milliseconds: with less than one, every
# waiting thread keeps a processor busy.
SWITCH_INTERVAL_S = 0.001
_STOP_TIMEOUT_S = 2.0
_LONG_WAIT_S = 0.1
_SHORT_WAIT_S = 0.0003
_FROZEN_WAIT_S = 0.01
MAX_SPEED = 20.0


class Step(NamedTuple):
    """One step of a module, as a `Watcher` gets it."""

    slot: str
    module: Module
    order: int  # steps with a lower number read their inputs before this one
    now: float
    took: float  # seconds
    read: Mapping[str, Stamped | None]
    wrote: Mapping[str, Stamped]


class Change(NamedTuple):
    """New settings, or another entry, for the steps of a module from `order` on."""

    slot: str
    module: Module
    order: int
    now: float
    entry: str
    params: Params
    replaced: bool
    handed_over: bool  # the new module took over what the old one remembered


class Watcher:
    """Is told what every module does. It is called between two steps, so it has to be quick."""

    def stepped(self, step: Step) -> None:
        """A module did a step. Called from the thread of that module."""

    def changed(self, change: Change) -> None:
        """A module was tuned or replaced. Called from the thread of that module."""

    def failed(self, slot: str, now: float, error: str) -> None:
        """A module stopped after an error. Called from the thread of that module."""

    def stopped(self) -> None:
        """The runtime stopped, and no module steps any more."""


@dataclass(frozen=True)
class Status:
    """How one module is doing."""

    slot: str
    entry: str
    state: str  # running, paused, failed or stopped
    error: str
    steps: int
    skipped: int
    target_hz: float
    actual_hz: float
    late_ms: Spread
    step_ms: Spread
    load: float  # share of the time spent in steps, 0 to 1


class Runtime:
    """Holds modules and the topics between them.

    `start` runs each module in its own thread, in real time. `advance` steps them in this
    thread without waiting, always in the same order, so a run can be repeated exactly.
    """

    def __init__(self, store: ConfigStore | None = None) -> None:
        self.bus = Bus()
        self.slots: dict[str, Slot[Module]] = {}
        self._store = store
        self._runners: dict[str, _Runner] = {}
        self._watchers = _Watchers()
        self._stop = threading.Event()
        self._running = False
        self._time = 0.0
        self._speed = 1.0
        # Time, clock reading and speed when the speed last changed. Replaced as one.
        self._anchor = (0.0, 0.0, 1.0)
        self._lock = threading.Lock()
        self._old_interval = sys.getswitchinterval()

    def __enter__(self) -> Runtime:
        self.start()
        return self

    def __exit__(self, *_: object) -> None:
        self.stop()

    @property
    def now(self) -> float:
        """Seconds since the runtime first started, not counting time spent stopped."""
        if self._running:
            began, reading, speed = self._anchor
            return began + (time.perf_counter() - reading) * speed
        return self._time

    @property
    def running(self) -> bool:
        """Whether the modules run in their own threads."""
        return self._running

    @property
    def speed(self) -> float:
        """How fast time passes while running live. 1 is real time, and 0 freezes it."""
        return self._speed

    def set_speed(self, speed: float) -> None:
        """Speed time up, slow it down, or freeze it with 0. Rates are per second of this time."""
        if not 0.0 <= speed <= MAX_SPEED:
            raise ValueError(f"speed must be 0 to {MAX_SPEED:g}, not {speed}")
        with self._lock:
            began, reading, old = self._anchor
            now = time.perf_counter()
            self._anchor = (began + (now - reading) * old, now, speed)
            self._speed = speed

    def add(
        self, name: str, source: Family[Any] | type[Module], entry: str | None = None
    ) -> Slot[Module]:
        """Add a module under `name`: an entry of a family, or a class with no alternatives."""
        if name in self.slots:
            raise WiringError(f"there is already a module called '{name}'")
        family = Family.single(name, source) if isinstance(source, type) else source
        if entry is None:
            entry = name if isinstance(source, type) else family.names()[0]

        def accept(module: Module) -> None:
            self._connect(name, module)

        slot: Slot[Module] = Slot(name, family, entry, self._store, accept)
        runner = _Runner(slot, self.bus, self.now, self._watchers)
        self.slots[name] = slot
        self._runners[name] = runner
        if self._running:
            runner.start(self)
        return slot

    def watch(self, watcher: Watcher) -> None:
        """Tell this one about every step from now on."""
        self._watchers.add(watcher)

    def unwatch(self, watcher: Watcher) -> None:
        self._watchers.remove(watcher)

    def pause(self, name: str) -> None:
        """Stop stepping a module. It can still be tuned and switched."""
        self._runners[name].paused = True

    def resume(self, name: str) -> None:
        self._runners[name].paused = False

    def read(self, topic: str) -> Stamped | None:
        """The latest value of a topic, or `None` if nothing was written."""
        found = self.bus.topics().get(topic)
        if found is None:
            raise LookupError(f"no topic called '{topic}'")
        return found.latest

    def publish(self, topic: str, value: Any, owner: str = "app") -> None:
        """Write a topic from outside the modules, such as a key press or a new map."""
        with self._lock:
            self.bus.writer(topic, type(value), owner).write(value, self.now)

    def refresh(self, *names: str) -> None:
        """Step these modules once, in this order, while time is frozen or stopped.

        Shows the effect of a change, such as moving the car, without letting time pass.
        """
        for name in names:
            if not self._running:
                self._runners[name].tick(self._time, speed=0.0)
            elif self._speed == 0.0:
                self._runners[name].refresh()

    def timeline(self, seconds: float) -> dict[str, list[tuple[float, float]]]:
        """When each module stepped in the last `seconds`, and how long each step took."""
        since = self.now - seconds
        return {name: runner.steps_since(since) for name, runner in self._runners.items()}

    def start(self) -> None:
        """Run every module in its own thread."""
        if self._running:
            raise RuntimeError("the runtime is already running")
        self._old_interval = sys.getswitchinterval()
        sys.setswitchinterval(SWITCH_INTERVAL_S)
        # Python now and then looks through all objects for those that nobody uses, which stops
        # every module for 50 ms. With those that are there by now set aside, it takes 1 ms.
        gc.collect()
        gc.freeze()
        self._stop.clear()
        self._anchor = (self._time, time.perf_counter(), self._speed)
        self._running = True
        for runner in self._runners.values():
            runner.start(self)

    def stop(self) -> None:
        """Stop every module after its current step."""
        if not self._running:
            return
        self._stop.set()
        for runner in self._runners.values():
            runner.join()
        self._time = self.now
        self._running = False
        for runner in self._runners.values():  # time passed while waiting for the others
            runner.schedule.forgive(self._time)
        sys.setswitchinterval(self._old_interval)
        gc.unfreeze()
        self._watchers.tell("stopped")

    def advance(self, seconds: float) -> None:
        """Step through `seconds` of time without waiting."""
        if self._running:
            raise RuntimeError("stop the runtime before advancing it")
        end = self._time + seconds
        while self._runners:
            runner = min(self._runners.values(), key=lambda r: r.schedule.due)
            if runner.schedule.due >= end - 1e-9:
                break
            self._time = max(self._time, runner.schedule.due)
            runner.tick(self._time)
            runner.reschedule(self._time)
        self._time = end

    def status(self) -> list[Status]:
        speed = self._speed if self._running else 1.0
        return [runner.status(self.now, self._running, speed) for runner in self._runners.values()]

    def unwritten(self) -> dict[str, list[str]]:
        """Inputs that no module writes, by module."""
        topics = self.bus.topics()
        missing = {
            name: [topic for topic in slot.current.inputs if topics[topic].writer is None]
            for name, slot in self.slots.items()
        }
        return {name: names for name, names in missing.items() if names}

    def _connect(self, name: str, module: Module) -> None:
        for topic, type_ in module.inputs.items():
            self.bus.reader(topic, type_)
        for topic, type_ in module.outputs.items():
            self.bus.writer(topic, type_, name)


class _Watchers:
    """Shared by the runners of one runtime."""

    def __init__(self) -> None:
        self.all: tuple[Watcher, ...] = ()
        self.order = itertools.count(1)
        self._lock = threading.Lock()

    def add(self, watcher: Watcher) -> None:
        with self._lock:
            self.all = (*(one for one in self.all if one is not watcher), watcher)

    def remove(self, watcher: Watcher) -> None:
        with self._lock:
            self.all = tuple(one for one in self.all if one is not watcher)

    def tell(self, what: str, *details: Any) -> None:
        """A watcher that fails is left out from then on, and no module notices."""
        for watcher in self.all:
            try:
                getattr(watcher, what)(*details)
            except Exception:
                log.exception("%s stopped watching after an error", type(watcher).__name__)
                self.remove(watcher)


class _Runner:
    """Steps the module in one slot."""

    def __init__(self, slot: Slot[Module], bus: Bus, now: float, watchers: _Watchers) -> None:
        self.slot = slot
        self.schedule = Schedule(now)
        self.paused = False
        self.error = ""
        self._bus = bus
        self._watchers = watchers
        self._timing = Timing()
        self._thread: threading.Thread | None = None
        self._refresh_wanted = threading.Event()
        self._refreshed = threading.Event()
        self._connect()

    def tick(self, now: float, speed: float = 1.0, step: bool = True) -> None:
        """Apply pending changes, then do one step. Not timed while frozen, at speed 0."""
        try:
            self._apply_changes(now)
            if step and not self.paused and not self.error:
                began = time.perf_counter()
                self._step(now)
                if speed:
                    late = (now - self.schedule.due) / speed
                    self._timing.record(now, late, time.perf_counter() - began)
        except Exception as error:
            self.error = f"{type(error).__name__}: {error}"
            log.exception("'%s' (%s) stopped after an error", self.slot.name, self.slot.entry)
            close(self.slot.current, self.slot.name)
            self._watchers.tell("failed", self.slot.name, now, self.error)

    def reschedule(self, now: float) -> None:
        self.schedule.next(self.slot.params.rate_hz, now)

    def start(self, runtime: Runtime) -> None:
        self.schedule = Schedule(runtime.now)
        self._thread = threading.Thread(
            target=self._loop, args=(runtime,), name=f"pyssarv-{self.slot.name}", daemon=True
        )
        self._thread.start()

    def refresh(self) -> None:
        self._refreshed.clear()
        self._refresh_wanted.set()
        self._refreshed.wait(_STOP_TIMEOUT_S)

    def steps_since(self, time: float) -> list[tuple[float, float]]:
        return self._timing.since(time)

    def join(self) -> None:
        if self._thread:
            self._thread.join(_STOP_TIMEOUT_S)
            if self._thread.is_alive():
                log.warning("'%s' is still busy and was left behind", self.slot.name)
            self._thread = None

    def status(self, now: float, running: bool, speed: float) -> Status:
        target = self.slot.params.rate_hz
        rate, late, step, load = self._timing.summary(now, target)
        state = "running" if running else "stopped"
        if self.paused:
            state = "paused"
        if self.error:
            state = "failed"
        return Status(
            slot=self.slot.name,
            entry=self.slot.entry,
            state=state,
            error=self.error,
            steps=self._timing.steps,
            skipped=self.schedule.skipped,
            target_hz=target,
            actual_hz=rate,
            late_ms=late,
            step_ms=step,
            load=load * speed,
        )

    def _loop(self, runtime: Runtime) -> None:
        try:
            self._run(runtime)
        finally:
            close(self.slot.current, self.slot.name)

    def _run(self, runtime: Runtime) -> None:
        stop = runtime._stop
        while not stop.is_set():
            speed = runtime.speed
            if speed == 0.0:  # frozen: take changes, but let no time pass
                wanted = self._refresh_wanted.is_set()
                self._refresh_wanted.clear()
                self.tick(runtime.now, speed, step=wanted)
                if wanted:
                    self._refreshed.set()
                stop.wait(_FROZEN_WAIT_S)
                continue
            wait = (self.schedule.due - runtime.now) / speed
            # A sleep overshoots in proportion to its length (6 ms on 20 ms on macOS), so sleep
            # half of what is left and look again. Long waits must also notice a stop or a new
            # speed.
            if wait > _LONG_WAIT_S:
                stop.wait(_LONG_WAIT_S / 2)
            elif wait > _SHORT_WAIT_S:
                time.sleep(wait / 2)
            elif wait > 0:
                time.sleep(wait)
            else:
                self.tick(runtime.now, speed)
                self.reschedule(runtime.now)

    def _apply_changes(self, now: float) -> None:
        # A module that failed may hold bad state, so its replacement starts fresh.
        before, hand_over = self.slot.current.params, not self.error
        replaced = self.slot.update(hand_over)
        if replaced:
            self.error = ""
            self._timing = Timing()
            self._connect()
        if self._watchers.all and (replaced or self.slot.current.params is not before):
            order, slot = next(self._watchers.order), self.slot
            module, params = slot.current, slot.current.params
            change = Change(
                slot.name, module, order, now, slot.entry, params, replaced, replaced and hand_over
            )
            self._watchers.tell("changed", change)

    def _connect(self) -> None:
        module = self.slot.current
        self._reads: dict[str, Topic] = {
            name: self._bus.reader(name, type_) for name, type_ in module.inputs.items()
        }
        self._writes: dict[str, Topic] = {
            name: self._bus.writer(name, type_, self.slot.name)
            for name, type_ in module.outputs.items()
        }
        self._seen: dict[str, int] = {}

    def _step(self, now: float) -> None:
        latest = {name: topic.latest for name, topic in self._reads.items()}
        watched = bool(self._watchers.all)
        order = next(self._watchers.order) if watched else 0
        began = time.perf_counter()
        module = self.slot.current
        outputs = module.step(Inputs(latest, now, self._seen), now) or {}
        took = time.perf_counter() - began
        self._seen = {name: stamped.count for name, stamped in latest.items() if stamped}
        wrote = {}
        for name, value in outputs.items():
            if name not in self._writes:
                raise WiringError(f"'{name}' is not one of the module's outputs")
            wrote[name] = self._writes[name].write(value, now)
        if watched:
            step = Step(self.slot.name, module, order, now, took, latest, wrote)
            self._watchers.tell("stepped", step)
