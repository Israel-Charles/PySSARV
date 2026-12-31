"""A gamepad plugged into the car's own computer.

Each `.toml` file in this folder says what the sticks and buttons of a gamepad are called. A
gamepad without a file is read as Linux says that all of them should be. The triggers can be in
two places then, and if they are only buttons, the right stick is the throttle.
"""

from __future__ import annotations

import math
import tomllib
from collections.abc import Collection, Mapping
from dataclasses import dataclass, replace
from importlib.resources import files

# Numbers of the Linux input system
SOUTH = 0x130  # the lowest of the four buttons on the right
STICK = 0x00
_RIGHT_X, _RIGHT_Y = 0x03, 0x04
_Z, _RZ = 0x02, 0x05  # the triggers, or the right stick of a gamepad that has none of the above
_GAS, _BRAKE = 0x09, 0x0A  # the triggers of many gamepads on Bluetooth
BUTTONS = ("by_hand", "driver", "stop", "start", "record", "mark")
_SPARE = {"record", "mark"}  # a gamepad without them can still drive
# Their drivers name the buttons on the right by place, and all others by letter.
_BY_PLACE = ("054c:", "057e:")  # Sony, Nintendo
_REST = 0.08  # share of a stick's way around its middle that counts as let go


@dataclass(frozen=True)
class Axis:
    """How far a stick or trigger can go."""

    low: int
    high: int

    def stick(self, value: int) -> float:
        """From -1 at the low end to 1 at the high end."""
        share = 2 * (value - self.low) / max(self.high - self.low, 1) - 1
        beyond = max(abs(share) - _REST, 0.0) / (1 - _REST)
        return math.copysign(min(beyond, 1.0), share)

    def trigger(self, value: int) -> float:
        """From 0 when let go to 1 when pressed."""
        share = (value - self.low) / max(self.high - self.low, 1)
        return min(max(share - _REST, 0.0) / (1 - _REST), 1.0)


@dataclass(frozen=True)
class Pressed:
    """What a person does with a gamepad. Forward and left are positive, up to 1."""

    throttle: float
    steering: float
    by_hand: bool  # held to drive by hand
    driver: bool  # held to let the driver drive
    stop: bool
    start: bool
    record: bool = False  # begin or end a recording
    mark: bool = False  # note this moment in it


NOTHING = Pressed(0.0, 0.0, by_hand=False, driver=False, stop=False, start=False)


@dataclass(frozen=True)
class Layout:
    """Which numbers the sticks and buttons of a gamepad have."""

    name: str
    axes: Mapping[str, int]  # steering, and either forward and back, or throttle
    buttons: Mapping[str, int]
    ids: tuple[str, ...] = ()  # vendor and product on USB or Bluetooth, such as 054c:05c4
    needs: tuple[int, ...] = ()  # buttons it has only when this layout is the right one

    def read(
        self, values: Mapping[int, int], held: Collection[int], limits: Mapping[int, Axis]
    ) -> Pressed:
        def at(name: str) -> tuple[Axis, int]:
            code = self.axes[name]
            axis = limits.get(code, Axis(-1, 1))
            return axis, values.get(code, 0)

        axis, value = at("steering")
        steering = -axis.stick(value)
        if "throttle" in self.axes:
            axis, value = at("throttle")
            throttle = -axis.stick(value)
        else:
            (forward, pressed), (back, pulled) = at("forward"), at("back")
            throttle = forward.trigger(pressed) - back.trigger(pulled)
        return Pressed(throttle, steering, **{name: self.buttons[name] in held for name in BUTTONS})


STANDARD = Layout(
    "standard",
    axes={"steering": STICK, "forward": _RZ, "back": _Z},
    buttons={
        "by_hand": 0x136, "driver": 0x137, "stop": 0x131, "start": 0x13B, "record": 0x134,
        "mark": 0x133,
    },
)  # fmt: skip


def layouts() -> list[Layout]:
    found = []
    for file in sorted(files(__name__).iterdir(), key=lambda one: one.name):
        if file.name.endswith(".toml"):
            found.append(_layout(tomllib.loads(file.read_text(encoding="utf-8"))))
    return found


def layout_for(id: str, buttons: Collection[int], axes: Collection[int]) -> Layout | None:
    """The layout of a gamepad, or None if it is not known and does not follow the standard."""
    for one in layouts():
        if id in one.ids and set(one.needs) <= set(buttons):
            return one
    needed = {code for name, code in STANDARD.buttons.items() if name not in _SPARE}
    if not {STICK} <= set(axes) or not needed <= set(buttons):
        return None
    layout = _standard(set(axes))
    if layout and id.startswith(_BY_PLACE):
        swapped = {"record": STANDARD.buttons["mark"], "mark": STANDARD.buttons["record"]}
        layout = replace(layout, buttons={**layout.buttons, **swapped})
    return layout


def _standard(axes: set[int]) -> Layout | None:
    """The standard, with the triggers where a gamepad with these axes has them."""
    if {_GAS, _BRAKE} <= axes:
        return replace(STANDARD, axes={"steering": STICK, "forward": _GAS, "back": _BRAKE})
    right_stick = {_RIGHT_X, _RIGHT_Y} <= axes
    if right_stick and {_Z, _RZ} <= axes:
        return STANDARD
    if right_stick or {_Z, _RZ} <= axes:
        throttle = _RIGHT_Y if right_stick else _RZ
        name = "standard, with the right stick as throttle"
        return replace(STANDARD, name=name, axes={"steering": STICK, "throttle": throttle})
    return None


def _layout(text: Mapping) -> Layout:
    layout = Layout(
        text["name"],
        text["axes"],
        text["buttons"],
        tuple(text["ids"]),
        tuple(text.get("needs", ())),
    )
    throttle = {"throttle"} if "throttle" in layout.axes else {"forward", "back"}
    if set(layout.axes) != {"steering"} | throttle or set(layout.buttons) != set(BUTTONS):
        raise ValueError(f"the layout '{layout.name}' is not complete")
    return layout
