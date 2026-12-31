"""Reads recordings."""

from __future__ import annotations

import json
import math
from collections.abc import Collection, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, NamedTuple

import numpy as np

from pyssarv.record import plain
from pyssarv.record.info import METADATA, RecordError, RunInfo
from pyssarv.record.mcap import McapError, Message, Place, read_chunk, read_index, read_times
from pyssarv.record.stream import EVENTS, MEMORY, SETTINGS, STEPS

_OWN = "pyssarv/"


class Value(NamedTuple):
    time: float
    count: int
    value: Any


@dataclass
class Segment:
    """10 s of a recording, with all that a repeat needs."""

    settings: dict[str, dict[str, Any]] = field(default_factory=dict)  # at its start, by slot
    left_out: list[str] = field(default_factory=list)  # topics and groups
    events: list[dict[str, Any]] = field(default_factory=list)
    steps: list[tuple[str, dict[str, Any]]] = field(default_factory=list)  # slot, and its log
    memory: dict[str, tuple[int, bytes]] = field(default_factory=dict)  # after which step
    values: dict[tuple[str, int], tuple[str, bytes]] = field(default_factory=dict)
    times: dict[tuple[str, int], float] = field(default_factory=dict)  # of values from elsewhere


class Recording:
    """One run in a file. It can be read while it is still being recorded."""

    def __init__(self, path: str | Path, trusted: Collection[str] = plain.OURS) -> None:
        self.path = Path(path)
        self._trusted = frozenset(trusted) | plain.OURS
        try:
            self._file = self.path.open("rb")
        except OSError as error:
            raise RecordError(f"{self.path}: {error.strerror or error}") from None
        try:
            self._index = read_index(self._file)
            if METADATA not in self._index.metadata:
                raise McapError("this was not recorded by PySSARV")
            self.info = RunInfo.of(self._index.metadata[METADATA])
        except (McapError, OSError, ValueError) as error:
            self._file.close()
            raise RecordError(f"{self.path}: {error}") from None
        channels = self._index.channels
        self.types = {one.topic: one.type for one in channels.values() if one.topic[:8] != _OWN}
        self.starts: list[float] = []  # of the segments
        self._segments: list[list[Place]] = []
        settings = next((one.id for one in channels.values() if one.topic == SETTINGS), None)
        for place in self._index.chunks:
            if settings in place.channels:
                self._segments.append([])
                self.starts.append(self._times(place, settings)[0] / 1e9)
            if self._segments:
                self._segments[-1].append(place)
        if not self.info.done and self._index.chunks:
            self.info.end = max(one.end for one in self._index.chunks) / 1e9

    def __enter__(self) -> Recording:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        self._file.close()

    def values(
        self, topic: str, since: float = -math.inf, until: float = math.inf
    ) -> Iterator[Value]:
        """What was written to a topic, in order."""
        for _, value in self.all_values({topic}, since, until):
            yield value

    def all_values(
        self, topics: Collection[str], since: float = -math.inf, until: float = math.inf
    ) -> Iterator[tuple[str, Value]]:
        """What was written to some topics, each of them in order."""
        last: dict[str, int] = {}
        for message in self._messages(topics, since, until):
            topic, time = message.channel.topic, message.time / 1e9
            if since <= time <= until and message.count > last.get(topic, 0):
                last[topic] = message.count
                yield topic, self._value(message)

    def latest(self, topics: Collection[str], now: float) -> dict[str, Value]:
        """The value that each topic had at some time, for those that had one."""
        found: dict[str, Message] = {}
        ids = {id_: one.topic for id_, one in self._index.channels.items() if one.topic in topics}
        for place in reversed(self._index.chunks):
            wanted = {ids[id_] for id_ in ids.keys() & place.channels.keys()} - found.keys()
            if not wanted or place.start / 1e9 > now:
                continue
            for message in self._chunk(place, ids.keys()):
                if message.channel.topic in wanted and message.time / 1e9 <= now:
                    found[message.channel.topic] = message
        return {topic: self._value(message) for topic, message in found.items()}

    def count(self, topic: str) -> int:
        """How many values a topic has. Those at the start of a segment can count twice."""
        channels = self._index.channels.items()
        return sum(self._index.counts[id_] for id_, one in channels if one.topic == topic)

    def table(
        self, topic: str, since: float = -math.inf, until: float = math.inf
    ) -> dict[str, np.ndarray]:
        """A topic as columns, with one row per value and `time` as the first column.

        Parts of a part have names such as `pose.x`. It works for topics without arrays.
        """
        return self.tables({topic}, since, until)[topic]

    def tables(
        self, topics: Collection[str], since: float = -math.inf, until: float = math.inf
    ) -> dict[str, dict[str, np.ndarray]]:
        """Several topics as columns. This takes hardly longer than one."""
        found: dict[str, dict[int, tuple[int, bytes]]] = {topic: {} for topic in topics}
        for message in self._messages(topics, since, until):
            topic = message.channel.topic
            if message.channel.encoding != plain.JSON:
                raise RecordError(f"'{topic}' holds arrays. Use values('{topic}')")
            if since <= message.time / 1e9 <= until:
                found[topic].setdefault(message.count, (message.time, bytes(message.data)))
        return {topic: self._table(topic, rows) for topic, rows in found.items()}

    def events(self) -> list[dict[str, Any]]:
        """Marks, changes of settings, and failures, in order. Each has a `kind` and a `now`."""
        return [json.loads(bytes(one.data)) for one in self._messages({EVENTS})]

    def settings(self) -> dict[str, dict[str, Any]]:
        """Every module and its settings when the recording began."""
        for message in self._messages({SETTINGS}):
            return json.loads(bytes(message.data))["slots"]
        return {}

    def steps(
        self, since: float = -math.inf, until: float = math.inf
    ) -> Iterator[tuple[str, dict[str, Any]]]:
        """When each module stepped, how long that took, and what it read and wrote, by slot.

        They come in parts of about a second. With limits, all parts that overlap are included.
        """
        for message in self._messages({STEPS}, since, until):
            log = self._load(message.channel.encoding, bytes(message.data))
            for slot, parts in log["slots"].items():
                for part in parts:
                    yield slot, part

    def segment(self, number: int) -> Segment:
        found = Segment()
        for place in self._segments[number]:
            for message in self._chunk(place):
                topic, data = message.channel.topic, bytes(message.data)
                if topic == SETTINGS:
                    start = json.loads(data)
                    found.settings, found.left_out = start["slots"], start.get("left_out", [])
                elif topic == EVENTS:
                    found.events.append(json.loads(data))
                elif topic == STEPS:
                    log = self._load(message.channel.encoding, data)
                    found.steps += [(slot, one) for slot, some in log["slots"].items()
                                    for one in some]  # fmt: skip
                    found.times |= {(name, count): time for name, count, time in log["outside"]}
                elif topic.startswith(MEMORY):
                    found.memory[topic.removeprefix(MEMORY)] = message.count, data
                else:
                    found.values[topic, message.count] = message.channel.encoding, data
        return found

    def _table(self, topic: str, found: dict[int, tuple[int, bytes]]) -> dict[str, np.ndarray]:
        rows = [found[count] for count in sorted(found)]
        times = {"time": np.array([time for time, _ in rows], dtype=float) / 1e9}
        try:
            return times | _columns(json.loads(b"[%s]" % b",".join(data for _, data in rows)))
        except (ValueError, TypeError, LookupError, AttributeError) as error:
            raise RecordError(f"{self.path}: '{topic}' is damaged ({error})") from None

    def _value(self, message: Message) -> Value:
        value = self._load(message.channel.encoding, bytes(message.data))
        return Value(message.time / 1e9, message.count, value)

    def _load(self, encoding: str, data: bytes) -> Any:
        try:
            return plain.load(encoding, data, self._trusted)
        except plain.PlainError as error:
            raise RecordError(f"{self.path}: {error}") from None

    def _messages(
        self, topics: Collection[str], since: float = -math.inf, until: float = math.inf
    ) -> Iterator[Message]:
        wanted = {id_ for id_, one in self._index.channels.items() if one.topic in topics}
        for place in self._index.chunks:
            if wanted & place.channels.keys() and place.end / 1e9 >= since:
                if place.start / 1e9 > until:
                    continue
                yield from self._chunk(place, wanted)

    def _times(self, place: Place, channel: int) -> list[int]:
        try:
            return read_times(self._file, place, channel) or [place.start]
        except (McapError, OSError) as error:
            raise RecordError(f"{self.path}: {error}") from None

    def _chunk(self, place: Place, wanted: Collection[int] | None = None) -> Iterator[Message]:
        try:
            yield from read_chunk(self._file, place, self._index.channels, wanted)
        except (McapError, OSError) as error:
            raise RecordError(f"{self.path}: {error}") from None


def _columns(rows: list[Any], prefix: str = "") -> dict[str, np.ndarray]:
    if not rows:
        return {}
    columns: dict[str, np.ndarray] = {}
    for name in dict.fromkeys(name for row in rows for name in row if name != "~"):
        values = [row.get(name) for row in rows]
        kinds = {type(value) for value in values}
        if dict in kinds and all(
            type(one) is not dict or one.get("~") == "float" for one in values
        ):
            values = [float(one["is"]) if type(one) is dict else one for one in values]
            kinds = {type(value) for value in values}
        if kinds == {dict}:
            columns |= _columns(values, f"{prefix}{name}.")
        elif kinds <= {int, float, type(None)} and kinds != {int}:
            columns[prefix + name] = np.array(values, dtype=float)
        elif kinds in ({int}, {bool}):
            columns[prefix + name] = np.array(values)
        else:
            column = np.empty(len(values), dtype=object)
            column[:] = [tuple(one) if type(one) is list else one for one in values]
            columns[prefix + name] = column
    return columns
