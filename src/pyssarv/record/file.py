"""One run on its way to the disk, and what is counted along the way."""

from __future__ import annotations

import dataclasses
import math
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from pyssarv.core import Step
from pyssarv.messages import CarState
from pyssarv.record import plain
from pyssarv.record.info import BY_HAND, METADATA, RecordError, RunInfo
from pyssarv.record.mcap import Channel, Chunk, Writer

ENDING = ".mcap"
FLUSH_S = 1.0  # how much a power cut can lose


@dataclass
class Tally:
    """What the list of runs shows about a run, or about a part of it."""

    laps: int = 0
    contacts: int = 0
    distance: float = 0.0
    top_speed: float = 0.0
    marks: int = 0
    drove: dict[str, float] = field(default_factory=dict)  # how long, by driver

    def add(self, other: Tally) -> None:
        self.laps += other.laps
        self.contacts += other.contacts
        self.distance += other.distance
        self.top_speed = max(self.top_speed, other.top_speed)
        self.marks += other.marks
        for who, seconds in other.drove.items():
            self.drove[who] = self.drove.get(who, 0.0) + seconds

    @property
    def longest(self) -> str:
        """Who drove for the longest time."""
        return max(self.drove, key=self.drove.__getitem__, default="")

    def tell(self, info: RunInfo) -> None:
        """Add this to what is known about a run."""
        info.laps += self.laps
        info.contacts += self.contacts
        info.distance += self.distance
        info.top_speed = max(info.top_speed, self.top_speed)
        info.marks += self.marks


class Meter:
    """Says what each step adds to a tally."""

    def __init__(self, driver: str = "") -> None:
        self.driver = driver  # the one that is chosen now
        self._state: tuple[float, CarState] | None = None
        self._control: tuple[float, str] | None = None  # who drove

    def read(self, step: Step) -> Tally | None:
        found = None
        control = step.wrote.get("control")
        if control is not None:
            last, self._control = self._control, (control.time, control.value.source)
            if last and last[1] != "none":
                who = {"driver": self.driver, "program": "program"}.get(last[1], BY_HAND)
                found = Tally(drove={who: max(0.0, control.time - last[0])})
        state = step.wrote.get("true_state")
        if state is None:
            return found
        last, self._state = self._state, (state.time, state.value)
        if last:
            before, now = last[1], state.value
            speed = abs(now.speed)
            found = found or Tally()
            found.distance = speed * max(0.0, state.time - last[0])
            found.top_speed = speed
            found.laps = max(0, now.laps - before.laps)
            found.contacts = max(0, now.contacts - before.contacts)
        return found


@dataclass
class RunFile:
    """A file that is being written."""

    writer: Writer
    info: RunInfo
    tally: Tally = field(default_factory=Tally)
    crashed_at: float = math.inf
    channels: int = 0

    def also(self, left_out: Iterable[str], unrepeatable: str) -> None:
        """Another part follows, with other things left out. One that can be repeated is enough."""
        self.info.left_out = sorted({*self.info.left_out, *left_out})
        if not unrepeatable:
            self.info.unrepeatable = ""

    def sum_up(self, end: float, done: bool = False) -> None:
        """Write what is known about the run by now."""
        info = dataclasses.replace(self.info, end=max(end, self.info.start))
        self.tally.tell(info)
        info.driver = self.tally.longest or info.driver
        self.writer.add_metadata(METADATA, info.texts(done))

    def write(self, channels: Sequence[Channel], chunks: Iterable[Chunk]) -> None:
        for channel in channels[self.channels :]:
            self.writer.add_channel(channel)
        self.channels = len(channels)
        for chunk in chunks:
            self.writer.add_chunk(chunk)


def new_path(folder: Path, info: RunInfo, title: str | None = None) -> Path:
    """A name for a new run that says when, where and who. It notes the time in `info`, too.

    It ends with the name of the run, or with another `title`.
    """
    when = datetime.now().astimezone()
    info.recorded = when.isoformat(timespec="seconds")
    driver = "" if info.driver == BY_HAND else info.driver  # another one may drive later
    parts = (f"{when:%Y-%m-%d_%H-%M-%S}", info.map, driver, info.name if title is None else title)
    name = "_".join(re.sub(r"[^A-Za-z0-9_]+", "-", part).strip("-") for part in parts if part)
    try:
        folder.mkdir(parents=True, exist_ok=True)
        for number in range(1, 100):
            path = folder / (name + (f"_{number}" if number > 1 else "") + ENDING)
            if not path.exists():
                break
    except OSError as error:
        raise RecordError(f"it cannot be written: {error}") from None
    return path


def memory_of(step: Step) -> bytes:
    """What a module remembers after this step."""
    inputs = {
        id(stamped.value): (topic, stamped.count)
        for topic, stamped in step.read.items()
        if stamped and not isinstance(stamped.value, (bool, int, float, str))
    }
    trusted = plain.OURS | {type(step.module).__module__.partition(".")[0]}
    return plain.dump_memory(step.module, inputs, trusted)
