"""Checks the VESC. It is only asked for values, never told to do something."""

from __future__ import annotations

import contextlib
import sys
import time
from importlib.resources import files
from pathlib import Path

import numpy as np

from pyssarv.car import vesc
from pyssarv.car.check import Report
from pyssarv.car.link import LinkError
from pyssarv.car.vesc import battery, protocol, settings
from pyssarv.car.vesc.board import USB_ID, Board, find
from pyssarv.car_specs import CarSpecs

_ASKED = 100
_SLOW_MS = 10.0
_USB = Path("/sys/bus/usb/devices")
_AXES = "xyz"
_SENSOR = (-40.0, 200.0)  # °C, a motor beyond this has no sensor


def check(report: Report, params: vesc.Vesc.Params, car: CarSpecs) -> None:
    report.title("VESC")
    try:
        port = find(params.port)
        board = Board(port)
    except LinkError as error:
        report.problem(str(error), *todo(error.reason))
        return
    try:
        report.good(f"{board.firmware}, on {port}")
        _measure(report, board, params, car)
        if report.live:
            _watch(report, board, params)
    except (LinkError, protocol.ProtocolError) as error:
        report.problem(str(error))
    finally:
        board.close()


def _measure(report: Report, board: Board, params: vesc.Vesc.Params, car: CarSpecs) -> None:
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
    found = board.settings()
    report.good(
        f"battery {_battery(values.battery_voltage, params, found)},"
        f" board {values.board_temperature:.0f} °C, motor {_motor_temperature(values)}"
    )
    if values.fault:
        report.problem(
            f"fault: {protocol.fault_name(values.fault)}",
            "In VESC Tool, type faults in the terminal to see more.",
        )
    if values.switched_off:
        report.note("its kill switch is pressed")
    _check_imu(report, imu, params)
    _check_settings(report, found, values.battery_voltage, params, car)


def _battery(volts: float, params: vesc.Vesc.Params, found: dict[str, float]) -> str:
    cells = params.cells or battery.cells_of(volts, found.get("cut_end", 0.0))
    return f"{volts:.1f} V, about {100 * battery.charge(volts, cells):.0f}% of {cells} cells"


def _motor_temperature(values: protocol.Values) -> str:
    coldest, hottest = _SENSOR
    known = coldest < values.motor_temperature < hottest
    return f"{values.motor_temperature:.0f} °C" if known else "without a temperature sensor"


def _check_settings(
    report: Report,
    found: dict[str, float],
    volts: float,
    params: vesc.Vesc.Params,
    car: CarSpecs,
) -> None:
    """Whether the settings stored in the VESC suit a car."""
    fastest = params.erpm_per_mps * max(car.max_acceleration, car.max_braking)
    better = settings.for_a_car(found, fastest)
    if "timeout" in found:
        _check_app_settings(report, found, better)
    if "cut_end" in found:
        _check_motor_settings(report, found, better, volts, params)
    if not {"timeout", "cut_end"} <= found.keys():
        report.note(
            "not all of its settings can be read with this firmware",
            "docs/car.md has the values that a car needs.",
        )


def _check_app_settings(report: Report, found: dict[str, float], better: dict[str, float]) -> None:
    timeout, brake = found["timeout"], found["timeout_brake"]
    then = f"brakes with {brake:g} A" if brake > 0 else "only lets the car roll"
    text = f"when the computer goes silent, it drives on for {timeout:.0f} ms, then {then}"
    if not timeout:
        text = "when the computer goes silent, it drives on for ever"
    if better.keys() & {"timeout", "timeout_brake"}:
        report.problem(text, _change(better, "timeout", "timeout_brake"))
    else:
        report.good(text)
    if "servo_output" in better:
        report.problem("the servo output is off, so it cannot steer",
                       _change(better, "servo_output"))  # fmt: skip
    if "app" in better:
        report.problem("the servo pin is used as an input, so it cannot steer",
                       _change(better, "app"))  # fmt: skip


def _check_motor_settings(
    report: Report,
    found: dict[str, float],
    better: dict[str, float],
    volts: float,
    params: vesc.Vesc.Params,
) -> None:
    if "allow_braking" in better:
        report.problem("Allow Braking is off, so a lower speed only lets the car roll",
                       _change(better, "allow_braking"))  # fmt: skip
    if params.slowest * params.erpm_per_mps < found["min_erpm"]:
        needed = found["min_erpm"] / params.erpm_per_mps
        report.problem(
            f"it lets go of the motor below {found['min_erpm']:.0f} ERPM, {needed:.2f} m/s",
            f"Set slowest in config/vesc.toml to more than that, now it is {params.slowest:g}.",
        )
    if "ramp" in better:
        report.problem(
            f"it changes the speed by only {found['ramp'] / params.erpm_per_mps:.1f} m/s², less"
            " than config/car_specs.toml says the car can",
            _change(better, "ramp"),
        )
    start, end = found["cut_start"], found["cut_end"]
    if volts <= end:
        report.problem(
            f"below {end:g} V the motor gets no current",
            "Charge the battery. If it is full, tell the VESC how many cells it has, such as 3:",
            "pyssarv vesc set --cells 3",
        )
    elif volts < start:
        report.note(f"below {start:g} V the motor gets less current, below {end:g} V none")


def _change(better: dict[str, float], *names: str) -> str:
    """What to type for these settings."""
    values = (
        f"{name}={settings.SETTINGS[name].typed(better[name])}" for name in names if name in better
    )
    return f"pyssarv vesc set {' '.join(values)}"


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
        if system == "linux" and USB_ID in on_usb(usb):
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


def on_usb(devices: Path = _USB) -> set[tuple[int, int]]:
    """The vendor and product of everything on USB, as Linux sees it."""
    found = set()
    for vendor in devices.glob("*/idVendor"):
        with contextlib.suppress(OSError, ValueError):  # it can vanish at any time
            product = vendor.with_name("idProduct").read_text()
            found.add((int(vendor.read_text(), 16), int(product, 16)))
    return found
