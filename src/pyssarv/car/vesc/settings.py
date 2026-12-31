"""The settings stored in a VESC that matter to a car: what they mean, and where they are.

A VESC sends its motor settings and its app settings as one block each. The number at the start
of a block tells its layout.
"""

from __future__ import annotations

import math
import struct
from collections.abc import Iterable
from dataclasses import dataclass

from pyssarv.car.vesc.protocol import APP_SETTINGS, MOTOR_SETTINGS, ProtocolError

BLOCKS = {MOTOR_SETTINGS: "motor", APP_SETTINGS: "app"}
CELL_START, CELL_END, CELL_FULL = 3.4, 3.0, 4.2  # V, for lithium batteries
_LONGEST_TIMEOUT = 250  # ms
_RAMP_STEP = 5000
_PPM_APPS = (1, 4)  # these need the pin that the servo is on
_UART = 3


@dataclass(frozen=True)
class Setting:
    tool: str  # its name in VESC Tool
    unit: str = ""
    low: float = 0.0
    high: float = 0.0
    choices: tuple[str, ...] = ()  # what 0, 1, 2 and so on stand for

    def show(self, value: float) -> str:
        if self.choices:
            known = value < len(self.choices)
            return self.choices[int(value)] if known else f"{value:g}"
        return f"{round(value, 3):.10g} {self.unit}"

    def typed(self, value: float) -> str:
        """This value as somebody types it."""
        return self.choices[int(value)] if self.choices else f"{value:.10g}"

    def read(self, text: str) -> float:
        """The value that somebody typed."""
        if self.choices:
            if text not in self.choices:
                raise ValueError(f"has to be one of: {', '.join(self.choices)}")
            return self.choices.index(text)
        try:
            value = float(text)
        except ValueError:
            raise ValueError(f"'{text}' is not a number") from None
        if not self.low <= value <= self.high:
            raise ValueError(f"has to be from {self.low:g} to {self.high:g} {self.unit}")
        return value


SETTINGS = {
    "timeout": Setting("Timeout", "ms", 50, 10000),
    "timeout_brake": Setting("Timeout Brake Current", "A", 0, 60),
    "servo_output": Setting("Enable Servo Output", choices=("off", "on")),
    "app": Setting(
        "APP to Use",
        choices=("none", "ppm", "adc", "uart", "ppm_uart", "adc_uart", "nunchuk", "nrf", "custom",
                 "pas", "adc_pas"),
    ),
    "allow_braking": Setting("Allow Braking", choices=("off", "on")),
    "ramp": Setting("Ramp eRPMs per second", "ERPM/s", 1000, 100000),
    "min_erpm": Setting("Minimum ERPM", "ERPM", 0, 10000),
    "cut_start": Setting("Battery Voltage Cutoff Start", "V", 5, 100),
    "cut_end": Setting("Battery Voltage Cutoff End", "V", 5, 100),
}  # fmt: skip

_TENTHS = ">h"
_START = struct.Struct(">BI")
_BATTERY = 54
_MEASURED_SIZE = 24


@dataclass(frozen=True)
class _Layout:
    places: dict[str, tuple[int, str]]
    measured: range = range(0)  # what the VESC finds out again at every start


def _motor(volts: str, speed: int, measured: int) -> _Layout:
    places = {
        "cut_start": (_BATTERY, volts),
        "cut_end": (_BATTERY + struct.calcsize(volts), volts),
        "min_erpm": (speed, ">f"),
        "allow_braking": (speed + 4, ">B"),
        "ramp": (speed + 5, ">f"),
    }
    return _Layout(places, range(measured, measured + _MEASURED_SIZE))


def _app(servo: int) -> _Layout:
    return _Layout({
        "timeout": (5, ">I"),
        "timeout_brake": (9, ">f"),
        "servo_output": (servo, ">B"),
        "app": (servo + 2, ">B"),
    })  # fmt: skip


_LAYOUTS = {
    (MOTOR_SETTINGS, 2525666056): _motor(">f", 357, 288),  # firmware 5.03
    (MOTOR_SETTINGS, 776184161): _motor(">f", 344, 273),  # 6.00 to 6.03
    (MOTOR_SETTINGS, 1065524471): _motor(_TENTHS, 333, 275),  # 6.05
    (MOTOR_SETTINGS, 788332866): _motor(_TENTHS, 339, 279),  # 6.06
    (MOTOR_SETTINGS, 1470992211): _motor(_TENTHS, 344, 280),  # 7.00
    (APP_SETTINGS, 3733512279): _app(27),  # 5.03
    (APP_SETTINGS, 486554156): _app(31),  # 6.00 to 6.03
    (APP_SETTINGS, 2099347128): _app(31),  # 6.05 and 6.06
    (APP_SETTINGS, 2384027283): _app(31),  # 7.00
}


def known(block: bytes) -> bool:
    """Whether the layout of this block is known."""
    if len(block) < _START.size:
        raise ProtocolError("these are not settings")
    return _START.unpack_from(block) in _LAYOUTS


def read(block: bytes) -> dict[str, float]:
    """The settings in a block that matter to a car."""
    found = {}
    for name, (at, kind) in _layout(block).places.items():
        (value,) = struct.unpack_from(kind, block, 1 + at)
        found[name] = value / 10 if kind == _TENTHS else value
    return found


def changed(block: bytes, **values: float) -> bytes:
    """The same block with other values for these settings. Everything else stays as it is."""
    places, new = _layout(block).places, bytearray(block)
    for name, value in values.items():
        at, kind = places[name]
        if kind != ">f":
            value = round(value * 10 if kind == _TENTHS else value)
        struct.pack_into(kind, new, 1 + at, value)
    return bytes(new)


def restored(saved: bytes, now: bytes) -> bytes:
    """A saved block, with what the VESC measures by itself as it is now."""
    measured = _layout(saved).measured
    _same_layout(saved, now)
    part = slice(1 + measured.start, 1 + measured.stop)
    new = bytearray(saved)
    new[part] = now[part]
    return bytes(new)


def differences(old: bytes, new: bytes) -> tuple[dict[str, tuple[float, float]], int]:
    """The settings of a car that differ, and how many bytes of other settings do.

    What the VESC measures by itself is left out.
    """
    layout = _layout(old)
    _same_layout(old, new)
    before, after = read(old), read(new)
    named = {name: (before[name], after[name]) for name in before if before[name] != after[name]}
    ours = set(layout.measured)
    for at, kind in layout.places.values():
        ours.update(range(at, at + struct.calcsize(kind)))
    pairs = enumerate(zip(old[1:], new[1:], strict=True))
    return named, sum(a != b and at not in ours for at, (a, b) in pairs)


def for_a_car(found: dict[str, float], fastest: float) -> dict[str, float]:
    """What to change so that these settings suit a car.

    `fastest` is how much its speed changes at most, in ERPM per second. The limits of the
    battery are left out, since they depend on its number of cells.
    """
    ramp = min(math.ceil(fastest / _RAMP_STEP) * _RAMP_STEP, SETTINGS["ramp"].high)
    rules = {
        "timeout": (lambda now: 0 < now <= _LONGEST_TIMEOUT, 150),
        "timeout_brake": (lambda now: now > 0, 5),
        "servo_output": (bool, 1),
        "app": (lambda now: now not in _PPM_APPS, _UART),
        "allow_braking": (bool, 1),
        "ramp": (lambda now: now <= 0 or now >= min(fastest, ramp), ramp),  # 0 is no limit
    }
    return {
        name: better
        for name, (suits, better) in rules.items()
        if name in found and not suits(found[name])
    }


def unfit(found: dict[str, float]) -> str:
    """Why a car must not drive with these settings. Empty if it may."""
    wrong = [
        f"{SETTINGS[name].tool} is {SETTINGS[name].show(found[name])}"
        for name in for_a_car(found, 0.0)
    ]
    return " and ".join((", ".join(wrong[:-1]), wrong[-1])) if len(wrong) > 1 else "".join(wrong)


def parse(texts: Iterable[str]) -> dict[str, float]:
    """The values in texts such as `timeout=150`."""
    values = {}
    for text in texts:
        name, equals, value = text.partition("=")
        if not equals or name not in SETTINGS:
            raise ValueError(f"'{text}' is not like timeout=150. There are: {', '.join(SETTINGS)}")
        try:
            values[name] = SETTINGS[name].read(value)
        except ValueError as error:
            raise ValueError(f"{name}: {error}") from None
    return values


def _layout(block: bytes) -> _Layout:
    if not known(block):
        raise ProtocolError("PySSARV does not know the settings of this firmware")
    layout = _LAYOUTS[_START.unpack_from(block)]
    last = max(at + struct.calcsize(kind) for at, kind in layout.places.values())
    if len(block) <= max(last, layout.measured.stop):
        raise ProtocolError("the settings are cut off")
    return layout


def _same_layout(one: bytes, other: bytes) -> None:
    if len(one) != len(other) or one[: _START.size] != other[: _START.size]:
        raise ProtocolError("these settings are of another firmware")
