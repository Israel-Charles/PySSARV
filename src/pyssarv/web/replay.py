"""Gets recordings ready for the page. All this runs in a process of its own.

The page first gets what is small and spans the whole run, such as where the car was. What fills
the views, the scans and drawings, follows in parts of a few seconds.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Iterable, Iterator
from typing import Any

import numpy as np

from pyssarv.messages import STALE_S, Drawing, distance_colors
from pyssarv.record.recording import Recording, Value
from pyssarv.record.repeat import Repeat, use_same_backend
from pyssarv.record.stream import DRAWN_AGAIN
from pyssarv.web.wire import describe_color, describe_track, pack

PART_S = 4.0
_MOST_ROWS = 30_000  # of the whole run, for a column
_FEW = 40  # drawings that are written less often than this are sent with the first message
_STATE = ("pose.x", "pose.y", "pose.heading", "speed", "side_speed", "steering", "touching",
          "contacts", "laps")  # fmt: skip
_TELEMETRY = ("speed", "motor_current", "battery_voltage", "battery_charge")
_SCANS = "scan"
_Table = dict[str, np.ndarray]


def open_run(path: str) -> bytes:
    """What the page needs to know about a run, packed."""
    with Recording(path) as recording:
        start = recording.info.start
        settings = recording.settings()
        drawings = _drawings(recording)
        few = {topic for topic in drawings if recording.count(topic) <= _FEW}
        advice = [topic for topic, type_ in recording.types.items() if type_ == "Advice"]
        tables = recording.tables(
            {"true_state", "command", "telemetry", "control", "odometry", *advice}
            & recording.types.keys()
        )
        from_odometry = _in_the_middle(recording) and {"true_state", "odometry"} <= tables.keys()
        if from_odometry:
            _follow_odometry(tables["true_state"], tables["odometry"])
        looks = [one["params"] for one in settings.values() if "color_far" in one["params"]]
        return pack(
            {
                "info": dataclasses.asdict(recording.info),
                "seconds": recording.info.end - start,
                "part_s": PART_S,
                "state": _columns(tables.get("true_state"), start, _STATE),
                "from_odometry": from_odometry,
                "asked": _columns(tables.get("command"), start, ("speed", "steering")),
                "telemetry": _columns(tables.get("telemetry"), start, _TELEMETRY),
                "control": list(_control(tables.get("control"), start)),
                "assists": {topic: list(_words(tables[topic], start)) for topic in advice},
                "events": list(_events(recording, settings)),
                "drivers": list(_drivers(recording, settings)),
                "settings": {
                    slot: {"entry": one["entry"], "params": _short(one["params"])}
                    for slot, one in settings.items()
                },
                "cars": list(_cars(recording)),
                "tracks": [
                    {"time": one.time - start, **describe_track(one.value)}
                    for one in recording.values("track")
                ],
                "few": _layers(recording, recording.all_values(few)),
                "layers": sorted(map(_layer, drawings)),
                "colors": _colors(looks[0]["color_far"]) if looks else None,
                "scans": _SCANS in recording.types,
            }
        )


def read_part(path: str, number: int) -> bytes:
    """The scans and drawings of a few seconds, and what was there just before, packed."""
    with Recording(path) as recording:
        start = recording.info.start
        since = start + number * PART_S
        many = {one for one in _drawings(recording) if recording.count(one) > _FEW} | {_SCANS}
        before = recording.latest(many, since)
        during = recording.all_values(many, np.nextafter(since, np.inf), since + PART_S)
        found = [*before.items(), *during]
        scans = [value for topic, value in found if topic == _SCANS]
        return pack(
            {
                "number": number,
                "layers": _layers(recording, (one for one in found if one[0] != _SCANS)),
                "scans": _scans(recording, scans, start),
            }
        )


def repeat_run(path: str, progress: Callable[[float], None]) -> dict[str, Any]:
    """Run it all again, and say whether anything differs."""
    with Recording(path) as recording:
        use_same_backend(recording.info)
        result = Repeat(recording).run(progress)
    return {
        "identical": result.identical,
        "values": result.values,
        "different": result.different,
        "first": str(result.first) if result.first else "",
        "driven": result.driven,
        "took": result.took,
        "played_back": result.played_back,
        "notes": result.notes,
    }


def _drawings(recording: Recording) -> set[str]:
    drawn = {topic for topic, type_ in recording.types.items() if type_ == Drawing.__name__}
    return drawn - DRAWN_AGAIN


def _layer(topic: str) -> str:
    return topic.removeprefix("draw_")


def _in_the_middle(recording: Recording) -> bool:
    """Whether everything was recorded as seen from the car, since it does not know where it is."""
    return "picture" in recording.settings()


def _follow_odometry(states: _Table, odometry: _Table) -> None:
    """Put the car where its measured speed and turning have led it."""
    if not states["time"].size or not odometry["time"].size:
        return
    lasted = np.diff(odometry["time"], prepend=odometry["time"][0])
    lasted[lasted > STALE_S] = 0.0  # nobody knows what it did meanwhile
    turned = lasted * odometry["yaw_rate"]
    heading = states["pose.heading"][0] + np.cumsum(turned)
    middle, ahead = heading - turned / 2, lasted * odometry["speed"]
    for name, path in (
        ("pose.x", np.cumsum(ahead * np.cos(middle))),
        ("pose.y", np.cumsum(ahead * np.sin(middle))),
        ("pose.heading", heading - states["pose.heading"][0]),
    ):
        states[name] = states[name][0] + np.interp(states["time"], odometry["time"], path)


def _columns(table: _Table | None, start: float, names: Iterable[str]) -> dict[str, Any] | None:
    """Some columns of a topic, with not too many rows. Times count from the start."""
    if table is None:
        return None
    every = max(1, -(-table["time"].size // _MOST_ROWS))
    columns = {"time": table["time"] - start}
    columns |= {name: table[name] for name in names if name in table}
    return {name.rpartition(".")[2]: _finite(column[::every]) for name, column in columns.items()}


def _finite(column: np.ndarray) -> np.ndarray:
    return np.nan_to_num(column.astype(np.float32), nan=-1.0)


def _changes(table: _Table | None, start: float, names: tuple[str, ...]) -> Iterator[tuple]:
    """When something in some columns changed, and what it was from then on."""
    if table is None or not table["time"].size:
        return
    last = None
    for time, *now in zip(
        table["time"].tolist(), *(table[name].tolist() for name in names), strict=True
    ):
        if now != last:
            yield time - start, *now
            last = now


def _control(table: _Table | None, start: float) -> Iterator[dict[str, Any]]:
    names = ("source", "held", "helping", "showing")
    for time, *values in _changes(table, start, names):
        yield {"time": time, **dict(zip(names, values, strict=True))}


def _words(table: _Table, start: float) -> Iterator[dict[str, Any]]:
    """What an assist did, in words."""
    last = None
    for time, acting, doing in _changes(table, start, ("acting", "doing")):
        words = doing if acting else ""
        if words != last:
            yield {"time": time, "doing": words}
            last = words


def _cars(recording: Recording) -> Iterator[dict[str, Any]]:
    """The measurements of the car, and each later change."""
    last = None
    for one in recording.values("car_specs"):
        if one.value != last:
            last = one.value
            yield {"time": one.time - recording.info.start, **dict(one.value)}


def _events(recording: Recording, settings: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """Marks, changes and failures, in words."""
    now = {slot: (one["entry"], one["params"]) for slot, one in settings.items()}
    for event in recording.events():
        text = event.get("text", "")
        if event["kind"] == "change":
            slot, entry, params = event["slot"], event["entry"], event["params"]
            old_entry, old = now.get(slot, ("", {}))
            now[slot] = entry, params
            changed = [
                f"{name.replace('_', ' ')} {_value(old.get(name))} \u2192 {_value(value)}"
                for name, value in params.items()
                if old.get(name) != value
            ]
            what = [entry.replace("_", " ")] if entry != old_entry else changed
            text = f"{slot.replace('_', ' ')}: {', '.join(what) or 'restarted'}"
        yield {"kind": event["kind"], "time": event["now"] - recording.info.start, "text": text}


def _drivers(recording: Recording, settings: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """Which driver was chosen, and each later choice."""
    if "driver" in settings:
        yield {"time": 0.0, "entry": settings["driver"]["entry"]}
    for event in recording.events():
        if event["kind"] == "change" and event["slot"] == "driver" and event["replaced"]:
            yield {"time": event["now"] - recording.info.start, "entry": event["entry"]}


def _value(value: Any) -> str:
    return f"{value:g}" if isinstance(value, float) else str(value)


def _short(params: dict[str, Any]) -> dict[str, str]:
    return {name: _value(value) for name, value in params.items()}


def _colors(far: float) -> dict[str, Any]:
    scale = vars(distance_colors(np.empty(0), far)) | {}
    del scale["values"]
    return scale


def _layers(
    recording: Recording, values: Iterable[tuple[str, Value]]
) -> dict[str, list[dict[str, Any]]]:
    start, from_car = recording.info.start, _in_the_middle(recording)
    layers: dict[str, list[dict[str, Any]]] = {}
    for topic, one in values:
        layers.setdefault(_layer(topic), []).append(
            {
                "time": one.time - start,
                "from_car": from_car or one.value.from_car,
                "shapes": [
                    {
                        "kind": shape.kind,
                        "color": describe_color(shape.color),
                        "size": shape.size,
                        "points": _small(shape.points),
                    }
                    for shape in one.value.shapes
                ],
            }
        )
    return layers


def _small(points: np.ndarray) -> np.ndarray:
    """In whole millimeters if they were stored like that, which takes half the space."""
    if points.size and points.dtype == np.float64 and np.abs(points).max() < 32.0:
        return np.rint(1000 * points).astype(np.int16).ravel()
    return points.astype(np.float32).ravel()


def _scans(recording: Recording, scans: list[Value], start: float) -> list[dict[str, Any]]:
    """The scans, each with where the car was when it was made, if this is known here."""
    if not scans:
        return []
    known = not _in_the_middle(recording)
    poses = _Poses(recording, scans[0].time - 1.0, scans[-1].time) if known else None
    found = []
    for one in scans:
        scan, whole = one.value, one.value.max_range < 65.0
        found.append(
            {
                "time": one.time - start,
                "pose": poses.of(one) if poses else None,
                "ranges": np.rint(1000 * scan.ranges).astype(np.uint16) if whole
                else scan.ranges.astype(np.float32),
                "first": scan.first_angle,
                "step": scan.step,
                "farthest": scan.max_range,
            }
        )  # fmt: skip
    return found


class _Poses:
    """Where the car was for each scan. A simulated LiDAR says which state it has read."""

    def __init__(self, recording: Recording, since: float, until: float) -> None:
        states = [value for value in recording.values("true_state", since, until)]
        if not states:
            states = list(recording.latest({"true_state"}, since).values())
        self._times = np.array([one.time for one in states])
        self._states = {one.count: one.value.pose for one in states}
        self._poses = list(self._states.values())
        self._read: dict[int, int] = {}
        for _, log in recording.steps(since, until):
            if _SCANS in log["outputs"] and "true_state" in log["inputs"]:
                wrote = log["wrote"][:, log["outputs"].index(_SCANS)]
                read = log["read"][:, log["inputs"].index("true_state")]
                self._read |= dict(zip(wrote.tolist(), read.tolist(), strict=True))

    def of(self, scan: Value) -> list[float] | None:
        pose = self._states.get(self._read.get(scan.count, 0))
        if pose is None and self._poses:
            at = int(np.searchsorted(self._times, scan.time, side="right")) - 1
            pose = self._poses[max(at, 0)]
        return list(pose) if pose else None
