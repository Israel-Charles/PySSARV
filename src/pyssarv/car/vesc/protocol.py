"""What is said between a computer and a VESC, as bytes. Nothing is sent or received here.

The numbers are the same in firmware 5.03 to 7.00.
"""

from __future__ import annotations

import struct
from binascii import crc_hqx
from dataclasses import dataclass

FIRMWARE, VALUES, CURRENT, BRAKE, RPM, SERVO, ALIVE, IMU = 0, 4, 6, 7, 8, 12, 30, 65
MOTOR_SETTINGS, APP_SETTINGS = 14, 17
STORE = {MOTOR_SETTINGS: 13, APP_SETTINGS: 16}
RESTART = 29
OLDEST = (5, 3)  # firmware

_LONGEST = 512  # bytes in one message
_VALUES = struct.Struct(">2h 4i h i h 4i 2i B i B 3h 2i B")
_IMU_FIELDS = 0b1_1111_1000  # acceleration and turning, each along x, y and z
_IMU = struct.Struct(">H6f")
FAULTS = (
    "", "over voltage", "under voltage", "gate driver", "too much current",
    "motor controller too hot", "motor too hot", "gate driver over voltage",
    "gate driver under voltage", "processor under voltage", "restarted by its watchdog",
    "encoder connection", "encoder signal too weak", "encoder signal too strong",
    "memory damaged", "current sensor 1", "current sensor 2", "current sensor 3",
    "unbalanced currents", "brake resistor", "resolver lost tracking", "resolver signal damaged",
    "resolver signal lost", "app settings damaged", "motor settings damaged",
    "encoder without magnet", "encoder magnet too strong", "phase filter", "encoder",
    "output voltage too low", "encoder slipped", "too fast", "too slow", "far too fast",
)  # fmt: skip


class ProtocolError(ValueError):
    """A message does not say what it should."""


@dataclass(frozen=True)
class Firmware:
    version: tuple[int, int]
    hardware: str
    id: str = ""  # no other VESC has the same

    def __str__(self) -> str:
        return f"VESC {self.hardware} with firmware {self.version[0]}.{self.version[1]:02d}"


@dataclass(frozen=True)
class Values:
    """What a VESC measures. Speed is in ERPM: the motor's rpm times its pole pairs."""

    board_temperature: float
    motor_temperature: float
    motor_current: float
    battery_current: float
    duty: float  # from -1 to 1
    erpm: float
    battery_voltage: float
    steps: int  # six for each electrical turn, less when turning back
    fault: int
    controller: int  # its number on a CAN bus
    timed_out: bool
    switched_off: bool  # by a kill switch wired to it


@dataclass(frozen=True)
class RawImu:
    """Along the axes of the board, in g and degrees per second."""

    acceleration: tuple[float, float, float]
    turning: tuple[float, float, float]


def packet(message: bytes) -> bytes:
    """A message, ready to send."""
    size = len(message)
    if not 0 < size <= _LONGEST:
        raise ProtocolError(f"a message cannot have {size} bytes")
    start = bytes((2, size)) if size < 256 else bytes((3, size >> 8, size & 0xFF))
    return start + message + crc_hqx(message, 0).to_bytes(2, "big") + b"\x03"


class Packets:
    """Finds the messages in what arrives, whatever is before, between or missing."""

    def __init__(self) -> None:
        self._waiting = bytearray()

    def feed(self, data: bytes) -> list[bytes]:
        """Add what has arrived. Returns the messages that are complete now."""
        self._waiting += data
        found, at = [], 0
        while at < len(self._waiting):
            size, message = self._message_at(at)
            if size is None:
                break  # more has to arrive
            if message is not None:
                found.append(message)
            at += size
        del self._waiting[:at]
        return found

    def clear(self) -> None:
        self._waiting.clear()

    def _message_at(self, at: int) -> tuple[int | None, bytes | None]:
        """How many bytes to go on by, and the message, if one begins here."""
        waiting = self._waiting
        width = {2: 1, 3: 2}.get(waiting[at])
        if width is None:
            return 1, None
        first = at + 1 + width
        if len(waiting) < first:
            return None, None
        size = int.from_bytes(waiting[at + 1 : first], "big")
        if not 0 < size <= _LONGEST:
            return 1, None
        end = first + size
        if len(waiting) < end + 3:
            return None, None
        message = bytes(waiting[first:end])
        check = int.from_bytes(waiting[end : end + 2], "big")
        if waiting[end + 2] != 3 or check != crc_hqx(message, 0):
            return 1, None
        return end + 3 - at, message


def rpm(erpm: float) -> bytes:
    """Hold this speed."""
    return struct.pack(">Bi", RPM, round(erpm))


def current(amperes: float) -> bytes:
    """Push with this much current. 0 lets the motor turn freely."""
    return struct.pack(">Bi", CURRENT, round(amperes * 1000))


def brake(amperes: float) -> bytes:
    """Slow down with this much current, in either direction."""
    return struct.pack(">Bi", BRAKE, round(amperes * 1000))


def servo(position: float) -> bytes:
    """Turn the servo to a position from 0 to 1."""
    return struct.pack(">Bh", SERVO, round(max(0.0, min(1.0, position)) * 1000))


def ask(what: int) -> bytes:
    """Ask for the FIRMWARE, the VALUES, the IMU or the settings."""
    return struct.pack(">BH", IMU, _IMU_FIELDS) if what == IMU else bytes((what,))


def firmware(message: bytes) -> Firmware:
    if len(message) < 3 or message[0] != FIRMWARE:
        raise ProtocolError("not a firmware version")
    name, _, rest = message[3:].partition(b"\0")
    return Firmware((message[1], message[2]), name.decode("ascii", "replace"), rest[:12].hex())


def values(message: bytes) -> Values:
    if len(message) < 1 + _VALUES.size or message[0] != VALUES:
        raise ProtocolError("these are not the values of a VESC with firmware 5.03 or newer")
    v = _VALUES.unpack_from(message, 1)
    return Values(
        board_temperature=v[0] / 10,
        motor_temperature=v[1] / 10,
        motor_current=v[2] / 100,
        battery_current=v[3] / 100,
        duty=v[6] / 1000,
        erpm=float(v[7]),
        battery_voltage=v[8] / 10,
        steps=v[13],
        fault=v[15],
        controller=v[17],
        timed_out=bool(v[23] & 1),
        switched_off=bool(v[23] & 2),
    )


def imu(message: bytes) -> RawImu | None:
    """What the IMU measures, or None if the board has none."""
    if len(message) < 1 + _IMU.size or message[0] != IMU:
        raise ProtocolError("not the values of an IMU")
    fields, *numbers = _IMU.unpack_from(message, 1)
    if fields != _IMU_FIELDS:
        raise ProtocolError("the IMU answered something else")
    if not any(numbers):
        return None
    return RawImu(tuple(numbers[:3]), tuple(numbers[3:]))


def fault_name(number: int) -> str:
    """What is wrong, or nothing."""
    return FAULTS[number] if number < len(FAULTS) else f"number {number}"
