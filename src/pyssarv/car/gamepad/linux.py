"""Reads gamepads on Linux, from `/dev/input/event*`."""

from __future__ import annotations

import contextlib
import os
import struct
import sys
from dataclasses import dataclass
from pathlib import Path

from pyssarv.car.gamepad import SOUTH, STICK, Axis, Layout, Pressed, layout_for
from pyssarv.car.link import LinkError

if sys.platform == "linux":
    import fcntl

_CLASS = Path("/sys/class/input")
_EVENT = struct.Struct("@llHHi")  # seconds, microseconds, kind, code, value
_BUTTON, _AXIS = 1, 3  # kinds
_LOST = (0, 3)  # events came faster than they were read
_BITS = 8 * struct.calcsize("@l")
_KEYS = 0x300  # one more than the highest button


@dataclass(frozen=True)
class Found:
    """A gamepad that Linux knows. This can be read without permission to use it."""

    path: str
    name: str
    id: str
    buttons: frozenset[int]
    axes: frozenset[int]

    @property
    def layout(self) -> Layout | None:
        return layout_for(self.id, self.buttons, self.axes)


def gamepads(folder: Path = _CLASS) -> list[Found]:
    """Every gamepad, the one that was plugged in first at the front."""
    found = []
    events = sorted(folder.glob("event*"), key=lambda one: int(one.name[5:]))
    for event in events:
        with contextlib.suppress(OSError, ValueError):  # it can vanish at any time
            about = event / "device"
            buttons = _bits((about / "capabilities/key").read_text())
            axes = _bits((about / "capabilities/abs").read_text())
            if SOUTH not in buttons or STICK not in axes:
                continue
            vendor, product = (
                (about / "id" / part).read_text().strip().lower() for part in ("vendor", "product")
            )
            name = (about / "name").read_text().strip()
            path = f"/dev/input/{event.name}"
            found.append(Found(path, name, f"{vendor}:{product}", buttons, axes))
    return found


class Pad:
    """An open gamepad."""

    def __init__(self, found: Found) -> None:
        if found.layout is None:
            raise LinkError("wrong", f"{found.name} ({found.id}) has no layout")
        self.found, self.layout = found, found.layout
        self.values: dict[int, int] = {}
        self.held: set[int] = set()
        self.limits: dict[int, Axis] = {}
        try:
            self._file = os.open(found.path, os.O_RDONLY | os.O_NONBLOCK)
        except PermissionError as error:
            raise LinkError("denied", f"no permission to read {found.path}") from error
        except OSError as error:
            raise LinkError("missing", f"{found.name} is gone") from error
        self._look()

    def poll(self) -> Pressed:
        """What is pressed now."""
        try:
            while data := os.read(self._file, 64 * _EVENT.size):
                self.take(data)
        except BlockingIOError:
            pass
        except OSError as error:
            raise LinkError("lost", f"{self.found.name} is gone") from error
        return self.layout.read(self.values, self.held, self.limits)

    def take(self, data: bytes) -> None:
        for _, _, kind, code, value in _EVENT.iter_unpack(data):
            if kind == _BUTTON:
                (self.held.add if value else self.held.discard)(code)
            elif kind == _AXIS:
                self.values[code] = value
            elif (kind, code) == _LOST:
                self._look()

    def close(self) -> None:
        with contextlib.suppress(OSError):
            os.close(self._file)

    def _look(self) -> None:
        """Read where everything is now, since only changes are reported."""
        try:
            for code in self.found.axes:
                value, low, high, *_ = struct.unpack("6i", self._ask(0x40 + code, 24))
                self.values[code], self.limits[code] = value, Axis(low, high)
            held = int.from_bytes(self._ask(0x18, _KEYS // 8), "little")
        except OSError as error:
            raise LinkError("lost", f"{self.found.name} is gone") from error
        self.held = {code for code in self.found.buttons if held >> code & 1}

    def _ask(self, what: int, size: int) -> bytes:
        answer = bytearray(size)
        fcntl.ioctl(self._file, 2 << 30 | size << 16 | ord("E") << 8 | what, answer)
        return bytes(answer)


def _bits(text: str) -> frozenset[int]:
    """The numbers of the bits that are set, in words from high to low."""
    number = 0
    for word in text.split():
        number = number << _BITS | int(word, 16)
    return frozenset(i for i in range(number.bit_length()) if number >> i & 1)
