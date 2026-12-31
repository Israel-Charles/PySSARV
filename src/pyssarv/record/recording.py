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
        last = 0
        for message in self._messages({topic}, since, until):
            time = message.time / 1e9
            if since <= time <= until and message.count > last:
                last = message.count
                encoding, data = message.channel.encoding, bytes(message.data)
                yield Value(time, message.count, self._load(encoding, data))

    def table(
        self, topic: str, since: float = -math.inf, until: float = math.inf
    ) -> dict[str, np.ndarray]:
        """A topic as columns, with one row per value and `time` as the first column.

        Parts of a part have names such as `pose.x`. It works for topics without arrays.
        """
        found = {}
        for message in self._messages({topic}, since, until):
            if message.channel.encoding != plain.JSON:
                raise RecordError(f"'{topic}' holds arrays. Use values('{topic}')")
            if since <= message.time / 1e9 <= until:
                found.setdefault(message.count, (message.time, bytes(message.data)))
        rows = [found[count] for count in sorted(found)]
        times = {"time": np.array([time for time, _ in rows], dtype=float) / 1e9}
        try:
            return times | _columns(json.loads(b"[%s]" % b",".join(data for _, data in rows)))
        except (ValueError, TypeError, LookupError, AttributeError) as error:
            raise RecordError(f"{self.path}: '{topic}' is damaged ({error})") from None

    def events(self) -> list[dict[str, Any]]:
        """Marks, changes of settings, and failures, in order. Each has a `kind` and a `now`."""
        return [json.loads(bytes(one.data)) for one in self._messages({EVENTS})]

    def settings(self) -> dict[str, dict[str, Any]]:
        """Every module and its settings when the recording began."""
        for message in self._messages({SETTINGS}):
            return json.loads(bytes(message.data))["slots"]
        return {}

    def steps(self) -> Iterator[tuple[str, dict[str, Any]]]:
        """When each module stepped, how long that took, and what it read and wrote, by slot."""
        for message in self._messages({STEPS}):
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
                    found.settings = json.loads(data)["slots"]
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
                for message in self._chunk(place):
                    if message.channel.id in wanted:
                        yield message

    def _times(self, place: Place, channel: int) -> list[int]:
        try:
            return read_times(self._file, place, channel) or [place.start]
        except (McapError, OSError) as error:
            raise RecordError(f"{self.path}: {error}") from None

    def _chunk(self, place: Place) -> Iterator[Message]:
        try:
            yield from read_chunk(self._file, place, self._index.channels)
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
