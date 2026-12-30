"""The settings stored in a VESC that matter to a car: where they are in the bytes it sends.

A VESC sends all its settings as one block. The number at its start tells the layout.
"""

from __future__ import annotations

import struct

from pyssarv.car.vesc.protocol import APP_SETTINGS, MOTOR_SETTINGS, ProtocolError

PPM_APPS = (1, 4)  # these need the pin that the servo is on
_TENTHS = ">h"
_BATTERY = 54
_START = struct.Struct(">BI")


def _motor(volts: str, speed: int) -> dict[str, tuple[int, str]]:
    return {
        "cut_start": (_BATTERY, volts),  # V, from here down the motor gets less current
        "cut_end": (_BATTERY + struct.calcsize(volts), volts),  # V, and from here none
        "slowest": (speed, ">f"),  # ERPM, below it the motor is let go
        "allow_braking": (speed + 4, ">B"),
        "ramp": (speed + 5, ">f"),  # ERPM per second
    }


def _app(servo: int) -> dict[str, tuple[int, str]]:
    return {
        "timeout": (5, ">I"),  # ms
        "timeout_brake": (9, ">f"),  # A
        "servo_output": (servo, ">B"),
        "app": (servo + 2, ">B"),
    }


_LAYOUTS = {
    (MOTOR_SETTINGS, 2525666056): _motor(">f", 357),  # firmware 5.03
    (MOTOR_SETTINGS, 776184161): _motor(">f", 344),  # 6.00 to 6.03
    (MOTOR_SETTINGS, 1065524471): _motor(_TENTHS, 333),  # 6.05
    (MOTOR_SETTINGS, 788332866): _motor(_TENTHS, 339),  # 6.06
    (MOTOR_SETTINGS, 1470992211): _motor(_TENTHS, 344),  # 7.00
    (APP_SETTINGS, 3733512279): _app(27),  # 5.03
    (APP_SETTINGS, 486554156): _app(31),  # 6.00 to 6.03
    (APP_SETTINGS, 2099347128): _app(31),  # 6.05 and 6.06
    (APP_SETTINGS, 2384027283): _app(31),  # 7.00
}


def read(message: bytes) -> dict[str, float] | None:
    """The settings in an answer, or None if the layout of this firmware is not known."""
    layout = _layout(message)
    if layout is None:
        return None
    try:
        found = {
            name: struct.unpack_from(kind, message, 1 + at)[0]
            for name, (at, kind) in layout.items()
        }
    except struct.error as error:
        raise ProtocolError("the settings are cut off") from error
    return {
        name: value / 10 if layout[name][1] == _TENTHS else value for name, value in found.items()
    }


def changed(message: bytes, **values: float) -> bytes:
    """The same block with other values for these settings. Everything else stays as it is."""
    layout = _layout(message)
    if layout is None:
        raise ProtocolError("the settings of this firmware are not known")
    block = bytearray(message)
    for name, value in values.items():
        at, kind = layout[name]
        if kind != ">f":
            value = round(value * 10 if kind == _TENTHS else value)
        struct.pack_into(kind, block, 1 + at, value)
    return bytes(block)


def _layout(message: bytes) -> dict[str, tuple[int, str]] | None:
    if len(message) < _START.size:
        raise ProtocolError("these are not settings")
    return _LAYOUTS.get(_START.unpack_from(message))
