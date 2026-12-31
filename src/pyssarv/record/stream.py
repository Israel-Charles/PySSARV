"""Packs what the modules do into chunks.

The chunks form segments of 10 s. A segment does not need the ones before it: it begins with all
settings, holds what each module remembers soon after its start, and every value that was read in
it. So a repeat can begin at any segment.
"""

from __future__ import annotations

import json
import re
from collections import Counter, deque
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from pyssarv.car.gamepad import Pressed
from pyssarv.car_specs import CarSpecs
from pyssarv.core import Change, Module, Params, Stamped, Step
from pyssarv.maps import Track
from pyssarv.messages import Device, Drawing, Imu, Odometry, Scan, Telemetry
from pyssarv.record import plain
from pyssarv.record.mcap import Channel, Chunk, ChunkBuilder

# Topics that hold how things were done, besides those of the modules
SETTINGS, EVENTS, STEPS, MEMORY = (
    "pyssarv/settings",
    "pyssarv/events",
    "pyssarv/steps",
    "pyssarv/memory/",
)
SEGMENT_S = 10.0
# Drawn again from the scan and the car's state when somebody looks.
DRAWN_AGAIN = frozenset({"draw_lidar", "draw_car"})

GROUPS = {
    "driving": "Where the car is, who drives, and what everyone asks for",
    "sensors": "Motor, battery, IMU, odometry, gamepad, and the state of each device",
    "lidar": "Every scan",
    "drawings": "What the driver and the assists drew",
    "repeating": "What each module read and remembered",
}
_TYPES = {Drawing: "drawings", Scan: "lidar"} | dict.fromkeys(
    (Telemetry, Imu, Odometry, Device, Pressed), "sensors"
)
_ALWAYS = (Track, CarSpecs)
_CATCH_UP_S = 1.0
_STILL_S = 1.0  # a value that is older than this is written again at the start of a segment
_RATES_S = 10  # over which the sizes are taken


def group_of(type_: type) -> str:
    """The group of a topic, or nothing if it is always recorded."""
    return "" if issubclass(type_, _ALWAYS) else _TYPES.get(type_, "driving")


def split_names(text: str) -> frozenset[str]:
    return frozenset(re.split(r"[\s,]+", text.strip())) - {""}


@dataclass
class _Log:
    """The steps of one module with the same inputs and outputs."""

    inputs: tuple[str, ...]
    outputs: tuple[str, ...]
    rows: list[tuple[int, float, float]] = field(default_factory=list)
    read: list[list[int]] = field(default_factory=list)
    wrote: list[list[int]] = field(default_factory=list)

    def plain(self) -> dict[str, Any]:
        order, now, took = zip(*self.rows, strict=True)
        return {
            "inputs": self.inputs,
            "outputs": self.outputs,
            "order": np.array(order, "<i8"),
            "now": np.array(now, "<f8"),
            "took": np.array(took, "<f4"),
            "read": np.array(self.read, "<u4").reshape(len(order), len(self.inputs)),
            "wrote": np.array(self.wrote, "<u4").reshape(len(order), len(self.outputs)),
        }


class Stream:
    """Takes steps and events in the order in which they happened.

    `emit` gets each finished chunk.
    """

    def __init__(
        self,
        emit: Callable[[Chunk], None],
        settings: Mapping[str, dict[str, Any]],
        trusted: Collection[str],
    ) -> None:
        self.leave_out: frozenset[str] = frozenset()
        self.channels: dict[tuple[str, str], Channel] = {}
        self.refused: dict[str, str] = {}  # why a topic cannot be stored
        self.began = self.now = 0.0
        self.waiting: set[str] = set()  # modules that have not said yet what they remember
        self._emit = emit
        self._trusted = trusted
        self._small, self._big = ChunkBuilder(), ChunkBuilder()
        self._settings = dict(settings)
        self._stored: dict[str, set[int]] = {}
        self._outside: list[tuple[str, int, float]] = []
        self._logs: dict[str, list[_Log]] = {}
        self._tracks: deque[tuple[Track, tuple[str, bytes]]] = deque(maxlen=4)
        self._written: Counter[str] = Counter()
        self._rates: deque[tuple[float, Counter[str]]] = deque(maxlen=_RATES_S)
        self._packing = {"small": 0.3, "big": 0.7}  # what is left of the size
        self._is_big: dict[str, bool] = {}
        self._sampled: dict[str, tuple[float, int]] = {}

    @property
    def size(self) -> int:
        """Bytes that wait for a chunk."""
        return self._small.size + self._big.size

    def begin(
        self, now: float, waiting: Collection[str], latest: Mapping[str, Stamped] = {}
    ) -> None:
        """Begin a segment. `waiting` are the modules that will say what they remember.

        `latest` is what the topics hold. What is written rarely, such as a drawing that does not
        change, is stored again, so that each segment has it.
        """
        self.flush(now)
        self.began, self.waiting = now, set(waiting)
        self._stored, self._outside = {}, []
        start = {"now": now, "slots": self._settings, "left_out": sorted(self.leave_out)}
        self._write_json(SETTINGS, now, start)
        for topic, stamped in latest.items():
            if stamped.time < now - _STILL_S:
                self._keep(topic, stamped)
        self._stored = {}  # a step that reads one of them says so

    def step(self, step: Step, memory: bytes | None) -> None:
        self.now = step.now
        for topic, stamped in step.wrote.items():
            self._keep(topic, stamped)
        for topic, stamped in step.read.items():
            if stamped and stamped.count not in self._stored.get(topic, ()):
                self._outside.append((topic, stamped.count, stamped.time))
                self._keep(topic, stamped)
        if "repeating" in self.leave_out:
            return
        self._log(step)
        if memory is not None:
            self.waiting.discard(step.slot)
            self._write(MEMORY + step.slot, plain.PACKED, "", step.order, step.now, memory)
        elif self.waiting and self.leave_out and step.now - self.began > _CATCH_UP_S:
            self.waiting.clear()  # too slow or not running, and must not keep the rest waiting

    def change(self, change: Change) -> None:
        setting = describe(change.module, change.entry, self._settings.get(change.slot, {}))
        self.use(
            change.slot, setting, change.order, change.now, change.replaced, change.handed_over
        )

    def use(
        self,
        slot: str,
        setting: dict[str, Any],
        order: int,
        now: float,
        replaced: bool,
        handed_over: bool,
    ) -> None:
        """A module has other settings for its steps from `order` on."""
        self.now = max(self.now, now)
        self._settings[slot] = setting
        self.event(
            "change", now, slot=slot, order=order, replaced=replaced, handed_over=handed_over,
            **setting,
        )  # fmt: skip

    def event(self, kind: str, now: float, **details: Any) -> None:
        self._write_json(EVENTS, now, {"kind": kind, "now": now, **details})

    def flush(self, now: float) -> None:
        """Pack all that waits."""
        logs = {slot: [log.plain() for log in logs] for slot, logs in self._logs.items()}
        if logs:
            _, data = plain.dump({"slots": logs, "outside": self._outside})
            self._write(STEPS, plain.PACKED, "", 0, now, data)
            self._logs, self._outside = {}, []
        for name, builder in (("small", self._small), ("big", self._big)):
            if builder.size:
                chunk = builder.finish()
                self._packing[name] = 0.7 * self._packing[name] + 0.3 * len(chunk.data) / chunk.size
                self._emit(chunk)
        if self._written:
            self._rates.append((now, self._written))
            self._written = Counter()

    def rates(self) -> dict[str, float]:
        """Packed bytes per second of each topic, also of those that are left out."""
        measured = list(self._rates)  # another thread may be adding to it
        if len(measured) < 2:
            return {}
        seconds = measured[-1][0] - measured[0][0]
        if seconds <= 0:
            return {}
        written: Counter[str] = Counter()
        for _, some in measured[1:]:
            written.update(some)
        kinds = ("small", "big")
        return {
            topic: size * self._packing[kinds[self._is_big.get(topic, False)]] / seconds
            for topic, size in written.items()
        }

    def _log(self, step: Step) -> None:
        logs = self._logs.setdefault(step.slot, [])
        inputs, outputs = tuple(step.read), tuple(step.module.outputs)
        if not logs or logs[-1].inputs != inputs or logs[-1].outputs != outputs:
            logs.append(_Log(inputs, outputs))
        log = logs[-1]
        log.rows.append((step.order, step.now, step.took))
        log.read.append([stamped.count if stamped else 0 for stamped in step.read.values()])
        wrote = step.wrote
        log.wrote.append([wrote[name].count if name in wrote else 0 for name in outputs])

    def _keep(self, topic: str, stamped: Stamped) -> None:
        stored = self._stored.setdefault(topic, set())
        if stamped.count in stored:
            return
        stored.add(stamped.count)
        value = stamped.value
        type_ = type(value)
        if topic in DRAWN_AGAIN or topic in self.refused:
            return
        sample = 0
        if self.leave_out and not self.waiting and self.is_left_out(topic, type_):
            before, count = self._sampled.get(topic, (-1.0, stamped.count - 1))
            if 0 <= self.now - before < 1.0:
                return
            self._sampled[topic] = self.now, stamped.count
            sample = max(stamped.count - count, 1)
        try:
            encoding, data = self._dump(value, type_)
        except plain.PlainError as error:
            self.refused[topic] = str(error)
            return
        if sample:
            self._written[topic] += sample * len(data)
            self._is_big[topic] = encoding == plain.PACKED
        else:
            self._write(topic, encoding, type_.__name__, stamped.count, stamped.time, data)

    def is_left_out(self, topic: str, type_: type) -> bool:
        group = group_of(type_)
        return group != "" and (topic in self.leave_out or group in self.leave_out)

    def _dump(self, value: Any, type_: type) -> tuple[str, bytes]:
        if type_ is not Track:
            return plain.dump(value, exact=type_ is not Drawing, trusted=self._trusted)
        for track, dumped in self._tracks:
            if track is value:
                return dumped
        self._tracks.append((value, plain.dump(value)))
        return self._tracks[-1][1]

    def _write_json(self, topic: str, now: float, body: dict[str, Any]) -> None:
        self._write(topic, plain.JSON, "", 0, now, json.dumps(body, separators=(",", ":")).encode())

    def _write(
        self, topic: str, encoding: str, type_: str, count: int, time: float, data: bytes
    ) -> None:
        channel = self.channels.get((topic, encoding))
        if channel is None:
            schema = _schema(data) if encoding == plain.JSON else b""
            channel = Channel(len(self.channels) + 1, topic, encoding, type_ or topic, schema)
            self.channels[topic, encoding] = channel
        big = encoding == plain.PACKED and not topic.startswith("pyssarv/")
        self._is_big[topic] = big
        self._written["repeating" if topic.startswith("pyssarv/") else topic] += len(data)
        (self._big if big else self._small).add(channel.id, count, max(0, round(time * 1e9)), data)


def describe(
    module: Module, entry: str, before: Mapping[str, Any], family: str = ""
) -> dict[str, Any]:
    """A module and its settings, so that it can be built again."""
    return {
        "family": family or before.get("family", ""),
        "entry": entry,
        "class": f"{type(module).__module__}:{type(module).__qualname__}",
        "outside": module.outside,
        "params": _values(module.params),
    }


def _values(params: Params) -> dict[str, Any]:
    return dict(params)


def _schema(data: bytes) -> bytes:
    """What JSON like this looks like, for programs that show it."""
    return json.dumps(_shape(json.loads(data))).encode()


def _shape(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return {"type": "object", "properties": {name: _shape(one) for name, one in value.items()}}
    if isinstance(value, list):
        return {"type": "array"}
    for type_, name in ((bool, "boolean"), (int | float, "number"), (str, "string")):
        if isinstance(value, type_):
            return {"type": name}
    return {}
