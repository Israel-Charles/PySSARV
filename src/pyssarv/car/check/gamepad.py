"""Checks the gamepad that is plugged into this computer."""

from __future__ import annotations

import sys

from pyssarv.car.check import Report
from pyssarv.car.check.vesc import on_usb, rules
from pyssarv.car.gamepad import BUTTONS, Pressed
from pyssarv.car.gamepad.linux import Found, Pad, gamepads
from pyssarv.car.link import LinkError

_8BITDO = 0x2DC8  # the vendor on USB


def check(report: Report) -> None:
    report.title("Gamepad")
    if sys.platform != "linux":
        report.note("here, the browser reads the gamepad. Press a button with the page open")
        return
    found = gamepads()
    if not found:
        report.note("none found. The car can also be driven from the page", *_no_driver(on_usb()))
    for one in found:
        _check_one(report, one)
    if report.live and found and found[0].layout:
        try:
            _watch(report, found[0])
        except LinkError as error:
            report.problem(str(error))


def _no_driver(usb: set[tuple[int, int]]) -> tuple[str, ...]:
    """What to do about a gamepad that is plugged in, but that Linux does not show as one."""
    ids = [f"{vendor:04x}:{product:04x}" for vendor, product in sorted(usb) if vendor == _8BITDO]
    if ids:
        return (
            f"An 8BitDo is on USB ({', '.join(ids)}). Switch the gamepad itself on. If it is on,",
            "Linux has no driver for it. This gives it one, then plug it in again:",
            *rules(),
            "If that does not help, start the gamepad in its D-input or Android mode.",
        )
    return (
        "If one is plugged in, Linux may have no driver for it. A Logitech F710 works with its"
        " switch on D.",
    )


def _check_one(report: Report, found: Found) -> None:
    what = f"{found.name}, {found.id}, on {found.path}"
    if not found.layout:
        report.problem(
            f"{what}: its buttons are not known",
            f"Its buttons: {_numbers(found.buttons)}",
            f"Its sticks and triggers: {_numbers(found.axes)}",
        )
        return
    try:
        Pad(found).close()
    except LinkError as error:
        denied = error.reason == "denied"
        report.problem(f"{what}: {error}", *(rules() if denied else ()))
        return
    report.good(f"{what}, read as {found.layout.name}")


def _watch(report: Report, found: Found) -> None:
    print(
        "\n  Try the sticks and buttons. Then hold a bumper and take out the battery, or walk away"
        "\n  with it: if the bumper still shows as held after a second, the car would drive on, so"
        "\n  do not use this gamepad without someone at the page. Ctrl-C to stop.\n"
    )
    pad = Pad(found)
    try:
        for _ in report.pictures():
            report.show(shown(pad.poll(), pad.held))
    finally:
        pad.close()


def shown(pressed: Pressed, held: set[int]) -> str:
    names = [name.replace("_", " ") for name in BUTTONS if getattr(pressed, name)]
    others = f" (buttons {_numbers(held)})" if held else ""
    return (
        f"  throttle {pressed.throttle:+.2f}, steering {pressed.steering:+.2f},"
        f" held: {', '.join(names) or 'nothing'}{others}"
    )


def _numbers(codes: frozenset[int] | set[int]) -> str:
    return ", ".join(f"{code:#x}" for code in sorted(codes))
