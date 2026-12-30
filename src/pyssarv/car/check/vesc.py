"""Checks the VESC. It is only asked for values, never told to do something."""

from __future__ import annotations

import sys
import time
from importlib.resources import files
from pathlib import Path

import numpy as np

from pyssarv.car import vesc
from pyssarv.car.check import Report
from pyssarv.car.link import LinkError
from pyssarv.car.vesc import protocol
from pyssarv.car.vesc.board import USB_ID, Board, find

_ASKED = 100
_SLOW_MS = 10.0
_USB = Path("/sys/bus/usb/devices")
_AXES = "xyz"


def check(report: Report, params: vesc.Vesc.Params) -> None:
    report.title("VESC")
    try:
        port = find(params.port)
        board = Board(port)
    except LinkError as error:
        report.problem(str(error), *todo(error.reason))
        return
    try:
        report.good(f"{board.firmware}, on {port}")
        _measure(report, board, params)
        if report.live:
            _watch(report, board, params)
    except (LinkError, protocol.ProtocolError) as error:
        report.problem(str(error))
    finally:
        board.close()


def _measure(report: Report, board: Board, params: vesc.Vesc.Params) -> None:
    took, values, imu = [], None, None
    for _ in range(_ASKED):
        began = time.perf_counter()
        answers = board.ask(protocol.VALUES, protocol.IMU)
        if len(answers) == 2:
            took.append(1000 * (time.perf_counter() - began))
        if protocol.VALUES in answers:
            values = protocol.values(answers[protocol.VALUES])
        if protocol.IMU in answers:
            imu = protocol.imu(answers[protocol.IMU])
    if values is None:
        report.problem("it says what it is, but does not tell what it measures")
        return
    lost = _ASKED - len(took)
    typical = f"answers in {np.median(took):.1f} ms" if took else "answers in part"
    if lost > 1 or np.median(took) > _SLOW_MS:
        report.problem(
            f"{typical}, {lost} of {_ASKED} answers were lost",
            "Try another cable or port, without a hub.",
        )
    else:
        report.good(typical)
    report.good(
        f"battery {values.battery_voltage:.1f} V, board {values.board_temperature:.0f} °C,"
        f" motor {values.motor_temperature:.0f} °C"
    )
    if values.fault:
        report.problem(
            f"fault: {protocol.fault_name(values.fault)}",
            "In VESC Tool, type faults in the terminal to see more.",
        )
    if values.switched_off:
        report.note("its kill switch is pressed")
    _check_imu(report, imu, params)
    report.note(
        "its timeout, timeout brake current and servo output can only be seen in VESC Tool",
        "docs/car.md has the values that a car needs.",
    )


def _check_imu(report: Report, imu: protocol.RawImu | None, params: vesc.Vesc.Params) -> None:
    if imu is None:
        report.note("no IMU, so turning is worked out from the steering")
        return
    strongest = int(np.argmax(np.abs(imu.acceleration)))
    up = ("-" if imu.acceleration[strongest] < 0 else "") + _AXES[strongest]
    if abs(imu.acceleration[strongest]) < 0.9:
        report.note("IMU found. Put the car on a level floor to see which way of it is up")
    elif up == params.imu_up:
        report.good(f"IMU, with its {up} up")
    else:
        report.note(
            f'its {up} is up now. If the car stands level, set imu_up = "{up}" in config/vesc.toml'
        )


def _watch(report: Report, board: Board, params: vesc.Vesc.Params) -> None:
    print("\n  Push the car forward by hand: speed and distance have to go up. Ctrl-C to stop.\n")
    start = None
    for _ in report.pictures():
        answers = board.ask(protocol.VALUES, protocol.IMU)
        if protocol.VALUES not in answers:
            continue
        values = protocol.values(answers[protocol.VALUES])
        start = values.steps if start is None else start
        distance = (values.steps - start) / 6 / (params.erpm / 60)
        lines = [
            f"  speed {values.erpm / params.erpm:+.2f} m/s ({values.erpm:+.0f} ERPM),"
            f" distance {distance:+.2f} m, battery {values.battery_voltage:.1f} V"
        ]
        imu = protocol.imu(answers[protocol.IMU]) if protocol.IMU in answers else None
        if imu:
            push = "  ".join(f"{n} {v:+.2f}" for n, v in zip(_AXES, imu.acceleration, strict=True))
            turn = "  ".join(f"{n} {v:+4.0f}" for n, v in zip(_AXES, imu.turning, strict=True))
            lines.append(f"  IMU: {push} g, turning {turn} °/s")
        report.show("\n".join(lines))


def todo(reason: str, system: str = sys.platform, usb: Path = _USB) -> tuple[str, ...]:
    """What to do when the VESC cannot be used."""
    if reason == "missing":
        if system == "linux" and _on_usb(usb):
            return ("Linux sees it on USB, but gave it no port:", "sudo modprobe cdc_acm")
        lines = ["It has to be on its battery, since USB does not power it.",
                 "Some USB cables only charge. Try another one."]  # fmt: skip
        if system == "win32":
            lines.append(
                "If the Device Manager shows it with a warning sign, let Windows Update look for"
                " its driver."
            )
        return tuple(lines)
    if reason == "denied":
        return ("Let everyone on this computer use it, then plug it in again:", *rules())
    if reason == "busy":
        lines = ["Close VESC Tool, and any other PySSARV."]
        if system == "linux":
            lines += ["If none is open, ModemManager may be trying it as a modem. To stop that:",
                      *rules()]  # fmt: skip
        return tuple(lines)
    if reason == "silent":
        return ("In VESC Tool, is USB or UART switched on under App Settings?",)
    return ('Set port = "..." in config/vesc.toml to choose it.',)


def rules() -> tuple[str, ...]:
    """How to let every program use the VESC and gamepads on Linux."""
    file = files("pyssarv.car") / "99-pyssarv.rules"
    return (
        f"sudo cp {file} /etc/udev/rules.d/",
        "sudo udevadm control --reload && sudo udevadm trigger",
    )


def _on_usb(devices: Path) -> bool:
    for vendor in devices.glob("*/idVendor"):
        try:
            product = vendor.with_name("idProduct").read_text()
            if (int(vendor.read_text(), 16), int(product, 16)) == USB_ID:
                return True
        except (OSError, ValueError):
            continue
    return False
