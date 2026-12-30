"""SCIP 2, the text that Hokuyo LiDARs speak. Nothing is sent or received here.

A request is one line. A reply repeats it, then has a line with a status, lines of data, and an
empty line. Numbers are written with 6 bits per character, and most lines end with a checksum.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

STOP, VERSION, SHAPE, SCANS = "QT", "VV", "PP", "MD"
OK, SCAN = "00", "99"  # statuses
NEAREST_MM = 21  # less than this stands for an error, or something right at the LiDAR
NOTHING_MM = 30000  # more than this stands for no echo

_ZERO = 0x30
_LINE = 64  # characters of data in one line
_LONGEST = 100_000  # bytes in one reply


class ScipError(ValueError):
    """A reply does not say what it should."""


@dataclass(frozen=True)
class Reply:
    request: str
    status: str
    lines: tuple[bytes, ...]


@dataclass(frozen=True)
class Shape:
    """Which way the beams of a scan point. Steps go counter-clockwise."""

    first: int
    last: int
    front: int  # the step that points straight ahead
    per_turn: int
    rate_hz: float
    model: str = ""

    @property
    def beams(self) -> int:
        return self.last - self.first + 1

    @property
    def step(self) -> float:
        return math.tau / self.per_turn

    @property
    def first_angle(self) -> float:
        return (self.first - self.front) * self.step


def request(what: str) -> bytes:
    return what.encode("ascii") + b"\n"


def scans(shape: Shape) -> str:
    """The request for every scan from now on, with every beam."""
    return f"{SCANS}{shape.first:04d}{shape.last:04d}00000"


def checksum(data: bytes) -> int:
    return (sum(data) & 0x3F) + _ZERO


def decode(characters: bytes, width: int) -> np.ndarray:
    """The numbers written with `width` characters each."""
    digits = np.frombuffer(characters, dtype=np.uint8).astype(np.int32) - _ZERO
    if digits.size % width or (digits.size and not 0 <= digits.min() <= digits.max() < 64):
        raise ScipError("these are not numbers")
    return digits.reshape(-1, width) @ (64 ** np.arange(width - 1, -1, -1, dtype=np.int32))


def encode(numbers: np.ndarray, width: int) -> bytes:
    shifts = 6 * np.arange(width - 1, -1, -1)
    digits = (np.asarray(numbers, dtype=np.int64)[:, None] >> shifts) & 0x3F
    return (digits + _ZERO).astype(np.uint8).tobytes()


def reply(asked: str, status: str, *lines: bytes) -> bytes:
    """What a LiDAR sends. `lines` get their checksum here."""
    return b"\n".join([asked.encode("ascii"), *map(_summed, (status.encode("ascii"), *lines))]) + (
        b"\n\n"
    )


def scan_reply(asked: str, milliseconds: int, distances: np.ndarray) -> bytes:
    data = encode(distances, 3)
    lines = [data[at : at + _LINE] for at in range(0, len(data), _LINE)]
    return reply(asked, SCAN, encode(np.array([milliseconds & 0xFFFFFF]), 4), *lines)


class Replies:
    """Finds the replies in what arrives."""

    def __init__(self) -> None:
        self._waiting = b""

    def feed(self, data: bytes) -> list[Reply]:
        """Add what has arrived. Returns the replies that are complete now, without damaged ones."""
        *blocks, self._waiting = (self._waiting + data).split(b"\n\n")
        if len(self._waiting) > _LONGEST:
            raise ScipError("this is not a Hokuyo LiDAR")
        return [found for block in blocks if (found := _reply(block.lstrip(b"\n")))]


def measured(found: Reply) -> tuple[int, np.ndarray]:
    """The LiDAR's clock in milliseconds, and the distances in millimeters."""
    if not found.lines:
        raise ScipError("a scan without data")
    clock, *lines = map(_checked, found.lines)
    return int(decode(clock, 4)[0]), decode(b"".join(lines), 3)


def fields(found: Reply) -> dict[str, str]:
    """The names and values of a reply such as `MODL:UST-10LX;`."""
    pairs = {}
    for line in found.lines:
        name, colon, rest = line.decode("ascii", "replace").partition(":")
        if colon:
            pairs[name] = rest.rpartition(";")[0]
    return pairs


def shape(found: Reply) -> Shape:
    about = fields(found)
    try:
        first, last, front, per_turn, per_minute = (
            int(about[name]) for name in ("AMIN", "AMAX", "AFRT", "ARES", "SCAN")
        )
    except (KeyError, ValueError):
        raise ScipError("the LiDAR does not say how it measures") from None
    if not (0 <= first <= front <= last < 10000 and per_turn > 0 and per_minute > 0):
        raise ScipError("the LiDAR says something impossible about how it measures")
    return Shape(first, last, front, per_turn, per_minute / 60, about.get("MODL", ""))


def _reply(block: bytes) -> Reply | None:
    asked, *lines = block.split(b"\n")
    if not lines or len(lines[0]) != 3 or checksum(lines[0][:2]) != lines[0][2]:
        return None
    return Reply(asked.decode("ascii", "replace"), lines[0][:2].decode("ascii"), tuple(lines[1:]))


def _summed(line: bytes) -> bytes:
    return line + bytes((checksum(line),))


def _checked(line: bytes) -> bytes:
    if len(line) < 2 or checksum(line[:-1]) != line[-1]:
        raise ScipError("a damaged line")
    return line[:-1]
