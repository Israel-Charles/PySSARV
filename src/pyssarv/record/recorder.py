"""Records what a simulation or a car does, for watching, repeating and comparing it later."""

from __future__ import annotations

import dataclasses
import logging
import math
import re
import shutil
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from pyssarv.car.gamepad import Pressed
from pyssarv.core import (
    Change,
    Component,
    ConfigStore,
    Family,
    Params,
    Runtime,
    Slot,
    Step,
    Watcher,
    param,
)
from pyssarv.messages import CarState
from pyssarv.record import plain
from pyssarv.record.info import BY_HAND, METADATA, RecordError, RunInfo, about_here
from pyssarv.record.mcap import Channel, Chunk, Writer
from pyssarv.record.stream import (
    DRAWN_AGAIN,
    GROUPS,
    SEGMENT_S,
    Stream,
    describe,
    group_of,
    split_names,
)

log = logging.getLogger(__name__)

_FLUSH_S = 1.0  # how much a power cut can lose
_BURST_S = 0.0003  # how long it packs before it lets the modules go on
_REST_S = 0.002
_IDLE_S = 0.02
_BEHIND = 500  # steps that wait, from which on it hurries
_LOST = 200_000  # and from which on it gives up
_AFTER_CRASH_S = 2.0


class Options(Component):
    """What is recorded, and when a recording ends by itself."""

    class Params(Params):
        keep_last: bool = param(
            True, help="Keep the latest minutes in memory, to save them after something happened."
        )
        keep_last_for: float = param(
            120.0, min=10.0, max=600.0, step=10.0, unit="s", help="How much that is."
        )
        leave_out: str = param(
            "", help="Topics or groups that are not recorded, such as: drawings, scan."
        )
        stop_after_laps: int = param(0, min=0, max=1000, help="Ends after this many. 0 for never.")
        stop_after: float = param(
            0.0, min=0.0, max=36000.0, step=10.0, unit="s", help="Ends after this. 0 for never."
        )
        stop_after_crash: bool = param(False, help="Ends 2 s after the car touched a wall.")
        leave_free: float = param(
            2.0, min=0.1, max=1000.0, step=0.5, unit="GB", help="Ends before the disk is this full."
        )


@dataclass
class _Tally:
    """What the list of runs shows about a run, or about a part of it."""

    laps: int = 0
    contacts: int = 0
    distance: float = 0.0
    top_speed: float = 0.0
    marks: int = 0
    drove: dict[str, float] = field(default_factory=dict)  # how long, by driver

    def tell(self, info: RunInfo) -> None:
        """Add this to what is known about a run."""
        info.laps += self.laps
        info.contacts += self.contacts
        info.distance += self.distance
        info.top_speed = max(info.top_speed, self.top_speed)
        info.marks += self.marks


@dataclass
class _Segment:
    began: float
    left_out: frozenset[str]
    unrepeatable: str  # why, if so
    chunks: list[Chunk] = field(default_factory=list)
    tally: _Tally = field(default_factory=_Tally)


@dataclass
class _File:
    writer: Writer
    info: RunInfo
    tally: _Tally = field(default_factory=_Tally)
    crashed_at: float = math.inf
    channels: int = 0

    def also(self, left_out: frozenset[str], unrepeatable: str) -> None:
        """Another part follows, with other things left out. One that can be repeated is enough."""
        self.info.left_out = sorted({*self.info.left_out, *left_out})
        if not unrepeatable:
            self.info.unrepeatable = ""

    def sum_up(self, end: float, done: bool = False) -> None:
        """Write what is known about the run by now."""
        info = dataclasses.replace(self.info, end=max(end, self.info.start))
        self.tally.tell(info)
        info.driver = _longest(self.tally.drove) or info.driver
        self.writer.add_metadata(METADATA, info.texts(done))


class Recorder(Watcher):
    """Listens to a runtime, and writes its runs to files.

    Modules only put a reference to what they did in a queue. Everything else happens in a thread
    of its own, in small portions. While nothing is recorded and `keep_last` is off, it does not
    listen at all. Everything here can be called from any thread.
    """

    def __init__(
        self,
        runtime: Runtime,
        about: Callable[[], dict[str, Any]],
        folder: str | Path = "recordings",
        store: ConfigStore | None = None,
    ) -> None:
        self.folder = Path(folder)
        self.options: Slot[Options] = Slot(
            "recording", Family.single("recording", Options), "recording", store
        )
        self.problem = ""  # why the last recording ended early
        self._runtime = runtime
        self._about = about
        self._lock = threading.RLock()
        self._queue: deque[Any] = deque()
        self._wanted: set[str] = set()  # modules that are to say what they remember
        self._stream: Stream | None = None
        self._past: deque[_Segment] = deque()
        self._file: _File | None = None
        self._awake = False
        self._thread: threading.Thread | None = None
        self._flushed_at = (0.0, 0.0)
        self._pressed: Pressed | None = None
        self._buttons: deque[str] = deque()
        self._last_state: tuple[float, CarState] | None = None
        self._last_control: tuple[float, str] | None = None  # who drove
        self._driver = ""

    # What a person or a program can do

    @property
    def params(self) -> Any:
        return self.options.params

    @property
    def recording(self) -> bool:
        return self._file is not None

    def wake(self) -> None:
        """Begin to keep the latest minutes, if the options say so, and to follow the buttons."""
        with self._lock:
            self._awake = True
            self._runtime.watch(self)
            self.apply()
            self._start_thread()

    def rest(self) -> None:
        """The opposite of `wake`. A recording goes on until `stop`."""
        with self._lock:
            self._awake = False
            self._follow_options()

    def tune(self, **changes: Any) -> None:
        self.options.tune(**changes)
        self.apply()

    def apply(self) -> None:
        """Use the options as they were set last."""
        with self._lock:
            self.options.update()
            self._follow_options()

    def start(self, name: str = "", note: str = "") -> Path:
        """Record from now on. Returns the file."""
        with self._lock:
            if self._file:
                raise RecordError("this is being recorded already")
            self.apply()
            file = self._open(name, note)
            if self._stream is None:
                self._listen()
            else:
                self._pack()
                self._begin_segment()
            self.problem = ""
            file.info.start = self._stream.began
            try:
                file.sum_up(file.info.start)
            except OSError as error:
                file.writer.abandon()
                self._follow_options()
                raise RecordError(f"it cannot be written: {error}") from None
            self._file = file
            return file.writer.path

    def stop(self) -> Path | None:
        """End the recording. Returns the file, or None if nothing was recorded."""
        with self._lock:
            if self._file is None:
                return None
            self._pack()
            self._flush()
            if self._file is None:  # it could not be written
                return None
            path = self._file.writer.path
            self._finish()
            self._follow_options()
            return path

    def save_last(self, name: str = "", note: str = "") -> Path:
        """Write the latest minutes to a file. Returns it."""
        with self._lock:
            if self._stream is None or not self.params.keep_last:
                raise RecordError("the last minutes are not kept. Switch on keep_last")
            self._pack()
            self._flush()
            segments = [one for one in self._past if one.chunks]
            if not segments:
                raise RecordError("nothing has happened yet")
            channels = list(self._stream.channels.values())
            drove: dict[str, float] = {}
            for one in segments:
                _add(drove, one.tally.drove)
            file = self._open(name, note, _longest(drove))
            file.info.unrepeatable = segments[0].unrepeatable
            for one in segments:
                one.tally.tell(file.info)
                file.also(one.left_out, one.unrepeatable)
            file.info.start = segments[0].began
            file.info.end = max(self._stream.now, file.info.start)
            chunks = [chunk for one in segments for chunk in one.chunks]
        try:
            file.sum_up(file.info.end)
            _write(file, channels, chunks)
            file.sum_up(file.info.end, done=True)
            file.writer.close()
        except OSError as error:
            file.writer.abandon()
            raise RecordError(f"it cannot be written: {error}") from None
        return file.writer.path

    def mark(self, text: str = "") -> None:
        """Note this moment, to find it again."""
        with self._lock:
            if self._stream is None:
                raise RecordError("nothing is being recorded")
            self._queue.append(("mark", self._runtime.now, str(text)[:200]))

    def status(self) -> dict[str, Any]:
        """For the page: what is going on, in a few numbers. It never waits for the disk."""
        file, past, now = self._file, list(self._past), self._runtime.now
        kept = min(now - past[0].began, self.params.keep_last_for) if past else 0.0
        return {
            "recording": file is not None,
            "file": file.writer.path.name if file else "",
            "seconds": max(0.0, now - file.info.start) if file else 0.0,
            "bytes": file.writer.size if file else 0,
            "kept": max(0.0, kept),
            "kept_bytes": sum(len(one.data) for some in past for one in list(some.chunks)),
            "problem": self.problem,
            "unrepeatable": self.why_not_repeatable(),
        }

    def groups(self) -> list[dict[str, Any]]:
        """Every topic that can be left out, by group, with its size per second once it is known."""
        stream = self._stream
        rates = stream.rates() if stream else {}
        refused = dict(stream.refused) if stream else {}
        out = split_names(self.params.leave_out)
        groups = {name: [] for name in GROUPS}
        for name, topic in sorted(self._runtime.bus.topics().items()):
            group = group_of(topic.type)
            if group and name not in DRAWN_AGAIN and topic.writer:
                groups[group].append(
                    {
                        "name": name,
                        "on": name not in out,
                        "rate": rates.get(name),
                        "problem": refused.get(name, ""),
                    }
                )
        return [
            {
                "name": name,
                "about": about,
                "on": name not in out,
                "topics": groups[name],
                "rate": rates.get(name) if name == "repeating" else _sum(groups[name]),
            }
            for name, about in GROUPS.items()
            if groups[name] or name == "repeating"
        ]

    def why_not_repeatable(self) -> str:
        """Why a run with these options could not be repeated, or nothing if it can."""
        out = split_names(self.params.leave_out)
        if not out:
            return ""
        if "repeating" in out:
            return "what each module read and remembered is left out"
        slots = self._runtime.slots
        inside = [slot.current for slot in slots.values() if not slot.current.outside]
        made = {topic for module in inside for topic in module.outputs}
        for module in inside:
            for topic, type_ in module.inputs.items():
                group = group_of(type_)
                if group and topic not in made and (topic in out or group in out):
                    return f"'{topic}' is left out, and cannot be worked out again"
        return ""

    # What the runtime calls

    def stepped(self, step: Step) -> None:
        if self._stream is not None:
            memory = None
            if step.slot in self._wanted:
                self._wanted.discard(step.slot)
                try:
                    memory = _memory_of(step)
                except Exception:  # this module will be played back in a repeat
                    log.exception("'%s' cannot say what it remembers", step.slot)
            self._queue.append((step, memory))
        for value in step.wrote.values():
            if type(value.value) is Pressed:
                self._follow_buttons(value.value)
        if self._thread is None and len(self._queue) > _BEHIND:
            with self._lock:
                if self._runtime.running:
                    self._start_thread()
                else:  # time does not wait for the thread
                    self._pack()

    def changed(self, change: Change) -> None:
        if self._stream is not None:
            self._queue.append(change)

    def failed(self, slot: str, now: float, error: str) -> None:
        if self._stream is not None:
            self._queue.append(("failed", now, f"{slot}: {error}"))

    def stopped(self) -> None:
        """The program ends, or the runtime is stopped for a while. Either way, the run is over."""
        try:
            self.stop()
        except Exception:
            log.exception("the recording could not be finished")

    # The thread

    def _start_thread(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._work, name="pyssarv-recorder", daemon=True)
            self._thread.start()

    def _work(self) -> None:
        while True:
            with self._lock:
                if self._stream is None and not self._awake:
                    self._thread = None
                    return
                try:
                    waiting = self._pack(_BURST_S)
                    self._keep_house()
                except Exception:
                    log.exception("recording stopped after an error")
                    self._give_up("it stopped after an error, see the terminal")
                    waiting = 0
            if waiting < _BEHIND:
                time.sleep(_REST_S if waiting or self._stream else _IDLE_S)

    def _pack(self, seconds: float = math.inf) -> int:
        """Take what waits in the queue, for this long. Returns how much is left."""
        queue, stream = self._queue, self._stream
        if stream is None:
            queue.clear()
            return 0
        if len(queue) > _LOST:
            queue.clear()
            self._give_up("this computer or its disk is too slow for it")
            return 0
        until = time.perf_counter() + seconds
        while queue:
            event = queue.popleft()
            if isinstance(event, Change):
                stream.change(event)
                if event.slot == "driver":
                    self._driver = event.entry
            elif isinstance(event[0], Step):
                step, memory = event
                stream.step(step, memory)
                self._count(step)
                self._flush_in_time(step.now)
                if self._stream is not stream:
                    return 0
            else:
                kind, now, text = event
                stream.event(kind, now, text=text)
                if kind == "mark":
                    for tally in self._tallies():
                        tally.marks += 1
            if time.perf_counter() > until:
                break
        return len(queue)

    def _keep_house(self) -> None:
        """What has to be done now and then, whether or not the modules step."""
        while self._buttons:
            try:
                button = self._buttons.popleft()
                if button == "mark":
                    self.mark()
                elif self._file:
                    self.stop()
                else:
                    self.start()
            except (RecordError, OSError) as error:
                self.problem = str(error)
        if self._stream is not None and time.monotonic() - self._flushed_at[1] > 2 * _FLUSH_S:
            self._flush()  # time is frozen or slow

    def _flush_in_time(self, now: float) -> None:
        if now - self._flushed_at[0] < _FLUSH_S:
            return
        self._flush()
        if self._stream is None:
            return
        if now - self._stream.began >= SEGMENT_S:
            self._begin_segment()

    def _flush(self) -> None:
        stream = self._stream
        if stream is None:
            return
        self._flushed_at = stream.now, time.monotonic()
        stream.flush(max(stream.now, stream.began))
        if self._file:
            try:
                self._file.writer.sync()
                self._check_space()
            except OSError as error:
                self._give_up(f"it cannot be written: {error}")

    def _begin_segment(self) -> None:
        stream, slots = self._stream, self._runtime.slots
        inside = {name for name, slot in slots.items() if not slot.current.outside}
        if "repeating" in stream.leave_out:
            inside = set()
        topics = self._runtime.bus.topics().items()
        stream.begin(stream.now, inside, {name: one.latest for name, one in topics if one.latest})
        why = self.why_not_repeatable()
        if self.params.keep_last and self._awake:
            self._past.append(_Segment(stream.began, stream.leave_out, why))
        if self._file:
            self._file.also(stream.leave_out, why)
            try:
                self._file.sum_up(stream.now)
            except OSError as error:
                self._give_up(f"it cannot be written: {error}")
        self._wanted = inside
        self._flushed_at = stream.began, time.monotonic()
        while len(self._past) > 1 and self._past[1].began < stream.now - self.params.keep_last_for:
            self._past.popleft()

    def _emit(self, chunk: Chunk) -> None:
        if self._past:
            self._past[-1].chunks.append(chunk)
        if self._file:
            try:
                _write(self._file, list(self._stream.channels.values()), [chunk])
            except OSError as error:
                self._give_up(f"it cannot be written: {error}")

    # Beginning and ending

    def _listen(self) -> None:
        """Take in what the modules do, from now on."""
        self._queue.clear()
        self._past.clear()
        settings = {
            name: describe(slot.current, slot.entry, {}, slot.family.name)
            for name, slot in self._runtime.slots.items()
        }
        self._stream = Stream(self._emit, settings, trusted=_trusted(self._runtime))
        self._stream.leave_out = split_names(self.params.leave_out)
        self._stream.now = self._runtime.now
        self._last_state = self._last_control = None
        driver = self._runtime.slots.get("driver")
        self._driver = driver.entry if driver else ""
        self._begin_segment()
        self._runtime.watch(self)

    def _follow_options(self) -> None:
        """Listen or not, and leave out what the options say."""
        out = split_names(self.params.leave_out)
        needed = self._file is not None or (self._awake and self.params.keep_last)
        if needed and self._stream is None:
            self._listen()
        elif self._stream is not None and not needed:
            self._stream = None
            self._queue.clear()
            self._past.clear()
            self._wanted = set()
            if not self._awake:
                self._runtime.unwatch(self)
        keep = self.params.keep_last and self._awake
        if self._stream is not None and (
            self._stream.leave_out != out or (keep and not self._past)
        ):
            self._pack()
            self._stream.leave_out = out
            self._begin_segment()
        if not keep:
            self._past.clear()

    def _open(self, name: str, note: str, driver: str = "") -> _File:
        """A new file with what is known at the start."""
        self._check_space()
        about = self._about()
        if driver:
            about["driver"] = driver
        info = RunInfo(
            name=name.strip()[:80],
            note=note.strip()[:2000],
            left_out=sorted(split_names(self.params.leave_out)),
            unrepeatable=self.why_not_repeatable(),
            **about_here(),
            **about,
        )
        when = datetime.now().astimezone()
        info.recorded = when.isoformat(timespec="seconds")
        driver = "" if info.driver == BY_HAND else info.driver  # another one may drive later
        parts = (f"{when:%Y-%m-%d_%H-%M-%S}", info.map, driver, info.name)
        title = "_".join(re.sub(r"[^A-Za-z0-9_]+", "-", part).strip("-") for part in parts if part)
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            for number in range(1, 100):
                path = self.folder / (title + (f"_{number}" if number > 1 else "") + ".mcap")
                if not path.exists():
                    break
            writer = Writer(path, f"pyssarv {info.version}")
        except OSError as error:
            raise RecordError(f"it cannot be written: {error}") from None
        return _File(writer, info)

    def _finish(self) -> None:
        file, self._file = self._file, None
        try:
            file.sum_up(self._stream.now, done=True)
            file.writer.close()
        except OSError as error:
            file.writer.abandon()
            self.problem = f"the end of the recording cannot be written: {error}"

    def _give_up(self, why: str) -> None:
        """End the recording, and let the car drive on."""
        self.problem = f"The recording ended: {why}."
        log.warning("%s", self.problem)
        if self._file:
            self._file.writer.abandon()
            self._file = None
        self._follow_options()

    def _check_space(self) -> None:
        folder = next((one for one in (self.folder, *self.folder.parents) if one.exists()), None)
        if folder is None:
            return
        free = shutil.disk_usage(folder).free / 1e9
        if free < self.params.leave_free:
            problem = f"only {free:.1f} GB are free, and leave_free is {self.params.leave_free:g}"
            if self._file:
                self._give_up(problem)
            else:
                raise RecordError(problem)

    def _tallies(self) -> list[_Tally]:
        """Those that count now."""
        found = [self._past[-1].tally] if self._past else []
        return [*found, self._file.tally] if self._file else found

    def _count(self, step: Step) -> None:
        """Add up what the list of runs shows, and end the recording if it is time."""
        control = step.wrote.get("control")
        if control is not None:
            last, self._last_control = self._last_control, (control.time, control.value.source)
            if last and last[1] != "none":
                who = {"driver": self._driver, "program": "program"}.get(last[1], BY_HAND)
                for tally in self._tallies():
                    _add(tally.drove, {who: max(0.0, control.time - last[0])})
        state = step.wrote.get("true_state")
        if state is None:
            return
        last, self._last_state = self._last_state, (state.time, state.value)
        if last:
            before, now = last[1], state.value
            speed, touched = abs(now.speed), max(0, now.contacts - before.contacts)
            for tally in self._tallies():
                tally.distance += speed * max(0.0, state.time - last[0])
                tally.top_speed = max(tally.top_speed, speed)
                tally.laps += max(0, now.laps - before.laps)
                tally.contacts += touched
            if touched and self._file:
                self._file.crashed_at = min(self._file.crashed_at, state.time)
        self._end_in_time(state.time)

    def _end_in_time(self, now: float) -> None:
        file, p = self._file, self.params
        if file and (
            0 < p.stop_after_laps <= file.tally.laps
            or 0 < p.stop_after <= now - file.info.start
            or (p.stop_after_crash and now - file.crashed_at >= _AFTER_CRASH_S)
        ):
            self._flush()
            if self._file:
                self._finish()
            self._follow_options()

    def _follow_buttons(self, pressed: Pressed) -> None:
        before, self._pressed = self._pressed, pressed
        if before is None:
            return
        for button in ("record", "mark"):
            if getattr(pressed, button) and not getattr(before, button):
                self._buttons.append(button)


def _write(file: _File, channels: list[Channel], chunks: list[Chunk]) -> None:
    for channel in channels[file.channels :]:
        file.writer.add_channel(channel)
    file.channels = len(channels)
    for chunk in chunks:
        file.writer.add_chunk(chunk)


def _add(drove: dict[str, float], more: dict[str, float]) -> None:
    for who, seconds in more.items():
        drove[who] = drove.get(who, 0.0) + seconds


def _longest(drove: dict[str, float]) -> str:
    return max(drove, key=drove.__getitem__, default="")


def _memory_of(step: Step) -> bytes:
    inputs = {
        id(stamped.value): (topic, stamped.count)
        for topic, stamped in step.read.items()
        if stamped and not isinstance(stamped.value, (bool, int, float, str))
    }
    trusted = plain.OURS | {type(step.module).__module__.partition(".")[0]}
    return plain.dump_memory(step.module, inputs, trusted)


def _trusted(runtime: Runtime) -> frozenset[str]:
    """Packages that define what is sent on the topics."""
    types = [topic.type for topic in runtime.bus.topics().values()]
    return plain.OURS | {type_.__module__.partition(".")[0] for type_ in types} - {"builtins"}


def _sum(topics: list[dict[str, Any]]) -> float | None:
    known = [one["rate"] for one in topics if one["rate"] is not None]
    return sum(known) if known else None
