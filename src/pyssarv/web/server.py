"""Serves the page, and links it to a running simulation over one WebSocket."""

from __future__ import annotations

import asyncio
import contextlib
import io
import itertools
import json
import logging
import math
import mimetypes
import socket
import time
import weakref
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import uvicorn
from PIL import Image
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.routing import Mount, WebSocketRoute
from starlette.staticfiles import StaticFiles
from starlette.websockets import WebSocket, WebSocketDisconnect

from pyssarv import __version__, compute
from pyssarv.car.hokuyo.seen import Seen
from pyssarv.control import ASSISTS, PRIORITY
from pyssarv.core import ConfigError, ParamError, UnknownEntry, WiringError, describe
from pyssarv.maps import MapError, Track, TrackOptions
from pyssarv.messages import ControlState, Drawing, ManualInput, Pose, Scale
from pyssarv.sim import Simulation
from pyssarv.web.access import Access, Role
from pyssarv.web.wire import pack

log = logging.getLogger(__name__)

# Windows takes these from the registry, where they can be wrong, and browsers then refuse them.
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("image/svg+xml", ".svg")

STATUS_HZ = 5.0
TIMELINE_S = 0.3
_HELLO_S = 10.0
_LARGEST_MESSAGE = 64 * 1024
_REFUSED = 4401  # WebSocket close code for a wrong key
_WRONG_KEY_S = 1.0  # what a wrong key costs, so that keys cannot be guessed quickly
_LAYER = "draw_"
_EXPECTED = (ParamError, ConfigError, MapError, UnknownEntry, WiringError, ValueError)


class NotAllowed(Exception):
    """The visitor may not do that."""


@dataclass(eq=False)
class Visitor:
    """One open page."""

    socket: WebSocket
    id: int
    name: str
    role: Role
    seen: dict[str, int] = field(default_factory=dict)  # drawings sent, by topic
    track: Track | None = None
    calls: asyncio.Queue = field(default_factory=asyncio.Queue)
    sending: asyncio.Lock = field(default_factory=asyncio.Lock)
    changed: asyncio.Event = field(default_factory=asyncio.Event)

    async def send(self, message: dict[str, Any]) -> None:
        data = pack(message)
        async with self.sending:
            await self.socket.send_bytes(data)


class Page:
    """The web application for one simulation.

    One visitor at a time is in control: they drive, tune and change settings, and the rest
    watch. Anyone with the control key can take over, or stop the car.
    """

    def __init__(self, sim: Simulation, access: Access, name: str, hz: float = 60.0) -> None:
        self.sim = sim
        self.access = access
        self.name = name
        self._period = 1.0 / hz
        self._ids = itertools.count(1)
        self._visitors: list[Visitor] = []
        self._driver: Visitor | None = None
        self._key_checks: weakref.WeakValueDictionary[str, asyncio.Lock] = (
            weakref.WeakValueDictionary()
        )
        self._presets: dict[str, list[str]] = {}
        self._maps: list[str] = []
        self._maps_read = -math.inf
        self._actions: dict[str, Callable[..., Any]] = {
            "tune": self._tune,
            "switch": self._switch,
            "save": self._save,
            "load": self._load,
            "speed": lambda value: sim.set_speed(float(value)),
            "hold": lambda held: sim.hold(bool(held)),
            "load_map": lambda name: sim.load_map(str(name)) and None,
            "generate_map": self._generate_map,
            "place": lambda x, y, heading: sim.place(_pose(x, y, heading)),
            "reset": sim.reset,
            "start_here": sim.start_here,
        }
        self.app = Starlette(
            routes=[
                WebSocketRoute("/link", self._link),
                Mount("/", StaticFiles(directory=Path(__file__).parent / "static", html=True)),
            ],
            middleware=[Middleware(_Headers)],
        )

    # The link with one visitor

    async def _link(self, socket: WebSocket) -> None:
        headers = socket.headers
        if not self.access.allows(headers.get("host", ""), headers.get("origin")):
            await socket.close(1008)
            return
        await socket.accept()
        visitor = None
        try:
            visitor = await self._welcome(socket)
            if visitor is None:
                return
            async with asyncio.TaskGroup() as tasks:
                tasks.create_task(self._send_frames(visitor))
                tasks.create_task(self._send_status(visitor))
                tasks.create_task(self._answer_calls(visitor))
                tasks.create_task(self._listen(visitor))
        except* (WebSocketDisconnect, RuntimeError) as gone:  # the page was closed or reloaded
            log.debug("a visitor left: %s", gone.exceptions)
        finally:
            if visitor in self._visitors:
                self._visitors.remove(visitor)
                self._release(visitor)
                if self._driver is None:
                    self.sim.left_alone()
                self._tell_everyone()

    async def _welcome(self, socket: WebSocket) -> Visitor | None:
        """Check the key, then send what does not change while running."""
        try:
            hello = json.loads(await asyncio.wait_for(socket.receive_text(), _HELLO_S))
            key, name = str(hello.get("key") or ""), str(hello.get("name") or "")[:40]
        except (TimeoutError, KeyError, ValueError, AttributeError):
            await socket.close(1008)
            return None
        role = await self._check(key, socket.client.host if socket.client else "")
        if role is None:
            log.warning("a visitor with a wrong key was refused")
            await socket.close(_REFUSED)
            return None
        number = next(self._ids)
        visitor = Visitor(socket, number, name or f"page {number}", role)
        self._visitors.append(visitor)
        if self._driver is None and self.access.keys is None:
            self._driver = visitor
        await visitor.send(
            {
                "type": "setup",
                "you": visitor.id,
                "role": role,
                "name": self.name,
                "version": __version__,
                "shared": self.access.keys is not None,
                "real": sorted(self.sim.real),
                "deadman": self.sim.deadman,
                "families": self._families(),
                "track_options": [asdict(info) for info in describe(TrackOptions)],
            }
        )
        self._tell_everyone()
        return visitor

    async def _check(self, key: str, address: str) -> Role | None:
        """One key at a time per address, and the next one waits after a wrong one."""
        turn = self._key_checks.setdefault(address, asyncio.Lock())
        async with turn:
            role = self.access.role(key)
            if role is None and key:
                await asyncio.sleep(_WRONG_KEY_S)
            return role

    async def _listen(self, visitor: Visitor) -> None:
        while True:
            text = await visitor.socket.receive_text()
            try:
                message = json.loads(text)
                kind = message["type"]
                if kind == "drive":
                    self._drive(visitor, message)
                elif kind == "ping":
                    await visitor.send({"type": "pong", "sent": float(message["sent"])})
                elif kind == "call" and message.get("do") == "hold":
                    await self._answer(visitor, message)  # never waits behind slower work
                elif kind == "call":
                    visitor.calls.put_nowait(message)
            except (KeyError, TypeError, ValueError, AttributeError) as error:
                log.warning("ignored a message from '%s': %r", visitor.name, error)

    def _drive(self, visitor: Visitor, message: dict[str, Any]) -> None:
        if visitor is not self._driver:
            return
        throttle, steering = float(message["throttle"]), float(message["steering"])
        if not (math.isfinite(throttle) and math.isfinite(steering)):
            raise ValueError("not a number")
        asked = ManualInput(
            throttle=max(-1.0, min(1.0, throttle)),
            steering=max(-1.0, min(1.0, steering)),
            active=bool(message["active"]),
            driver=bool(message.get("driver")),
        )
        self.sim.drive(str(message["source"]), asked)

    async def _answer_calls(self, visitor: Visitor) -> None:
        """Do what the visitor asks, one thing at a time and in order."""
        while True:
            await self._answer(visitor, await visitor.calls.get())

    async def _answer(self, visitor: Visitor, message: dict[str, Any]) -> None:
        reply: dict[str, Any] = {"type": "reply", "id": message.get("id")}
        try:
            await self._do(visitor, str(message.get("do")), message.get("with") or {})
        except (*_EXPECTED, NotAllowed) as error:
            reply["error"] = str(error)
        except Exception as error:
            log.exception("'%s' failed", message.get("do"))
            reply["error"] = f"{type(error).__name__}: {error}"
        await visitor.send(reply)
        self._tell_everyone()

    async def _do(self, visitor: Visitor, action: str, details: dict[str, Any]) -> None:
        if visitor.role != "control":
            raise NotAllowed("this key only allows watching")
        if action == "take_control":
            self._release(self._driver)
            self._driver = visitor
            return
        stopping = action == "hold" and details.get("held") is True
        if visitor is not self._driver and not stopping:
            raise NotAllowed("take control first")
        if action not in self._actions:
            raise ValueError(f"unknown action '{action}'")
        await asyncio.to_thread(self._actions[action], **details)

    def _release(self, visitor: Visitor | None) -> None:
        """Let go of the car if this visitor was driving."""
        if visitor is not None and visitor is self._driver:
            self._driver = None
            for source in PRIORITY:
                self.sim.drive(source, ManualInput())

    def _tell_everyone(self) -> None:
        for visitor in self._visitors:
            visitor.changed.set()

    # What visitors see

    async def _send_frames(self, visitor: Visitor) -> None:
        following = time.perf_counter()
        while True:
            if visitor.track is not self.sim.track:
                visitor.track = self.sim.track
                await visitor.send(await asyncio.to_thread(_describe_track, visitor.track))
            await visitor.send(self._frame(visitor))
            following = max(following + self._period, time.perf_counter())
            await asyncio.sleep(following - time.perf_counter())

    def _frame(self, visitor: Visitor) -> dict[str, Any]:
        runtime = self.sim.runtime
        state, control = self.sim.state, runtime.read("control")
        layers = {}
        for name, topic in runtime.bus.topics().items():
            latest = topic.latest
            if topic.type is Drawing and latest and visitor.seen.get(name) != latest.count:
                visitor.seen[name] = latest.count
                place = state.pose.to_map if state and latest.value.from_car else np.asarray
                layers[name.removeprefix(_LAYER)] = [
                    {
                        "kind": shape.kind,
                        "color": _color(shape.color),
                        "size": shape.size,
                        "points": place(shape.points).astype(np.float32).ravel(),
                    }
                    for shape in latest.value.shapes
                ]
        return {
            "type": "frame",
            "now": runtime.now,
            "state": asdict(state) if state else None,
            "control": asdict(control.value) if control else None,
            "doing": self._doing(control.value) if control else {},
            "unable": self._unable(),
            "layers": layers,
            "asked": self._asked(),
            "wheels": self._wheels() if "wheels" in self.sim.real else None,
            "lidar": self._lidar() if "LiDAR" in self.sim.real else None,
            "gamepad": self._gamepad() if "car_gamepad" in runtime.slots else None,
        }

    def _asked(self) -> float:
        """The speed that the car is told, or would be told if its motor was in use."""
        command = self.sim.runtime.read("command")
        vesc = self.sim.runtime.slots.get("vesc")
        fastest = vesc.params.top_speed if vesc else math.inf
        return max(-fastest, min(fastest, command.value.speed)) if command else 0.0

    def _lidar(self) -> dict[str, Any]:
        """Whether the real LiDAR answers, and what it sees in a few numbers."""
        lidar, scan = self.sim.runtime.read("hokuyo"), self.sim.runtime.read("scan")
        ready = bool(lidar and lidar.value.ready)
        return {
            "ready": ready,
            "problem": lidar.value.problem if lidar else "looking for it",
            "seen": asdict(Seen.of(scan.value)) if ready and scan else None,
        }

    def _wheels(self) -> dict[str, Any]:
        """What the controller of the real motor says."""
        read = self.sim.runtime.read
        telemetry, vesc = read("telemetry"), read("vesc")
        return {
            "speed": telemetry.value.speed if telemetry else None,
            "battery": telemetry.value.battery_voltage if telemetry else None,
            "charge": telemetry.value.battery_charge if telemetry else None,
            "current": telemetry.value.motor_current if telemetry else None,
            "ready": bool(vesc and vesc.value.ready),
            "problem": vesc.value.problem if vesc else "looking for it",
        }

    def _gamepad(self) -> dict[str, Any]:
        """The gamepad on the car's own computer."""
        pad, pressed = (self.sim.runtime.read(name) for name in ("pad", "car_gamepad"))
        return {
            "ready": bool(pad and pad.value.ready),
            "name": pad.value.about if pad else "",
            "problem": pad.value.problem if pad else "looking for it",
            "pressed": asdict(pressed.value) if pressed else None,
        }

    def _doing(self, control: ControlState) -> dict[str, str]:
        """What each assist does right now, or would do, in words."""
        advice = {
            name: self.sim.runtime.read(name).value for name in (*control.helping, *control.showing)
        }
        return {name: one.doing for name, one in advice.items() if one.acting}

    def _unable(self) -> dict[str, str]:
        """Why an assist that is not off cannot help."""
        advice = {name: self.sim.runtime.read(name) for name in ASSISTS}
        return {name: one.value.unable for name, one in advice.items() if one and one.value.unable}

    async def _send_status(self, visitor: Visitor) -> None:
        while True:
            visitor.changed.clear()
            await visitor.send(self._status())
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(visitor.changed.wait(), 1.0 / STATUS_HZ)
            await asyncio.sleep(0.02)  # gathers changes that come together, as from a slider

    def _status(self) -> dict[str, Any]:
        runtime = self.sim.runtime
        now, speed = runtime.now, runtime.speed
        timeline = runtime.timeline(TIMELINE_S)
        modules = []
        for status in runtime.status():
            steps = timeline.get(status.slot, [])
            starts = np.array([start - now for start, _ in steps], dtype=np.float32)
            lengths = np.array([length for _, length in steps], dtype=np.float32)
            modules.append({**asdict(status), "starts": starts, "lengths": lengths})
        topics = []
        for name, topic in sorted(runtime.bus.topics().items()):
            latest = topic.latest
            topics.append(
                {
                    "name": name,
                    "type": topic.type.__name__,
                    "writer": topic.writer,
                    "count": latest.count if latest else 0,
                    "age": max(0.0, now - latest.time) if latest else None,
                }
            )
        return {
            "type": "status",
            "now": now,
            "speed": speed,
            "backend": compute.active_backend(),
            "timeline_s": TIMELINE_S,
            "modules": modules,
            "topics": topics,
            "slots": {
                name: {
                    "family": slot.family.name,
                    "entry": slot.entry,
                    "values": dict(slot.params),
                    "presets": self._presets_of(name),
                }
                for name, slot in runtime.slots.items()
            },
            "maps": self._map_names(),
            "map": self.sim.track.name,
            "driver": self._driver.id if self._driver else None,
            "visitors": [
                {"id": visitor.id, "name": visitor.name, "role": visitor.role}
                for visitor in self._visitors
            ],
        }

    def _families(self) -> dict[str, Any]:
        return {
            slot.family.name: {
                entry: {
                    "about": slot.family.about(entry),
                    "params": [asdict(info) for info in describe(slot.family.get(entry).Params)],
                }
                for entry in slot.family.names()
            }
            for slot in self.sim.runtime.slots.values()
        }

    def _presets_of(self, name: str) -> list[str]:
        """Kept in memory, because reading them means reading a file."""
        slot = self.sim.runtime.slots[name]
        key = slot.family.config_key(slot.entry)
        if key not in self._presets:
            try:
                self._presets[key] = slot.presets()
            except ConfigError:
                self._presets[key] = []
        return self._presets[key]

    def _map_names(self) -> list[str]:
        if time.monotonic() - self._maps_read > 2.0:
            self._maps = self.sim.maps.names() if self.sim.maps else []
            self._maps_read = time.monotonic()
        return self._maps

    # What visitors do

    def _slot(self, name: str):
        slots = self.sim.runtime.slots
        if name not in slots:
            raise ValueError(f"no module called '{name}'")
        return slots[name]

    def _tune(self, slot: str, values: dict[str, Any]) -> None:
        self._slot(slot).tune(**values)

    def _switch(self, slot: str, entry: str) -> None:
        self._slot(slot).switch(entry)

    def _save(self, slot: str, preset: str | None = None) -> None:
        self._slot(slot).save(_preset_name(preset))
        self._presets.clear()

    def _load(self, slot: str, preset: str | None = None) -> None:
        self._slot(slot).load(preset)

    def _generate_map(self, options: dict[str, Any], save_as: str | None = None) -> None:
        self.sim.generate_map(TrackOptions.checked(options), save_as or None)
        self._maps_read = -math.inf


class _Headers:
    """Tells the browser to load nothing from elsewhere, and to notice a new version."""

    _ADDED = (
        (b"content-security-policy", b"default-src 'self'; img-src 'self' data:; "
         b"base-uri 'none'; form-action 'none'; frame-ancestors 'none'"),
        (b"cache-control", b"no-cache"),
        (b"x-content-type-options", b"nosniff"),
    )  # fmt: skip

    def __init__(self, app: Any) -> None:
        self._app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        async def with_headers(message: Any) -> None:
            if message["type"] == "http.response.start":
                message["headers"] = [*message["headers"], *self._ADDED]
            await send(message)

        await self._app(scope, receive, with_headers)


def listen(host: str, port: int) -> socket.socket:
    """Open the port. Visitors who come before the server runs wait for it."""
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):  # Windows would share the port otherwise
            server.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind((host, port))
        server.listen()
    except OSError:
        server.close()
        raise
    return server


def make_server(page: Page) -> uvicorn.Server:
    """A server to `run` with the socket from `listen`."""
    return uvicorn.Server(
        uvicorn.Config(
            page.app,
            log_level="warning",
            ws_max_size=_LARGEST_MESSAGE,
            timeout_graceful_shutdown=1,
            lifespan="off",
        )
    )


def _describe_track(track: Track) -> dict[str, Any]:
    image = io.BytesIO()
    Image.fromarray(np.where(track.free[::-1], 255, 0).astype(np.uint8)).save(image, "PNG")
    line = track.centerline
    return {
        "type": "track",
        "name": track.name,
        "resolution": track.resolution,
        "origin": list(track.origin),
        "height": track.free.shape[0],
        "width": track.free.shape[1],
        "image": np.frombuffer(image.getvalue(), dtype=np.uint8),
        "start_line": [list(end) for end in track.start_line] if track.start_line else None,
        "centerline": None if line is None else line[:, :2].astype(np.float32).ravel(),
    }


def _color(color: str | Scale) -> str | dict[str, Any]:
    if isinstance(color, str):
        return color
    return vars(color) | {"values": np.asarray(color.values, dtype=np.float32)}


def _pose(x: float, y: float, heading: float) -> Pose:
    pose = Pose(float(x), float(y), float(heading))
    if not all(math.isfinite(value) for value in pose):
        raise ValueError("not a number")
    return pose


def _preset_name(name: str | None) -> str | None:
    if name is None:
        return None
    name = str(name).strip()
    if not 0 < len(name) <= 40:
        raise ValueError("a preset name needs 1 to 40 characters")
    return name
