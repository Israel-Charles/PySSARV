"""Checks the LiDAR."""

from __future__ import annotations

import ipaddress
import math
import time

import numpy as np

from pyssarv.car.check import Report, network
from pyssarv.car.hokuyo import Hokuyo
from pyssarv.car.hokuyo.scanner import Scanner
from pyssarv.car.link import LinkError
from pyssarv.car_specs import CarSpecs
from pyssarv.messages import Scan

_MEASURED_S = 2.0
_WIDE, _HIGH = 61, 25  # characters in the picture
_NAMES = (("ahead", 0), ("left", 90), ("right", -90))


def check(report: Report, params: Hokuyo.Params) -> None:
    report.title(f"LiDAR at {params.address}")
    try:
        scanner = Scanner(params.address)
    except LinkError as error:
        report.problem(*_explained(error, params.address))
        return
    try:
        _measure(report, scanner, params)
        if report.live:
            _watch(report, scanner, params)
    except LinkError as error:
        report.problem(str(error), "It talks to one program at a time: is another one using it?")
    finally:
        scanner.close()


def _measure(report: Report, scanner: Scanner, params: Hokuyo.Params) -> None:
    clocks, newest, until = [], None, math.inf
    while time.monotonic() < until:
        distances = scanner.poll(0.05)
        if distances is not None:
            if newest is None:
                until = time.monotonic() + _MEASURED_S
            newest = distances
            clocks.append(scanner.clock)
    report.good(scanner.about)
    shape = scanner.shape
    steps = np.diff(clocks) % (1 << 24)
    lost = int(np.sum(np.maximum(np.round(steps * shape.rate_hz / 1000) - 1, 0)))
    rate = 1000 * steps.size / max(steps.sum(), 1)
    text = f"{rate:.0f} scans per second, {shape.beams} beams each"
    if scanner.damaged or lost > 0.05 * len(clocks):
        report.problem(
            f"{text}, but {lost} were lost and {scanner.damaged} damaged",
            "Is this computer busy with something else, or is the cable damaged?",
        )
    else:
        report.good(text)
    out = _module(scanner, params, newest)
    if "scan" in out:
        report.good(_summary(out["scan"]))
    else:
        report.problem(out["hokuyo"].problem, "The car would not drive with this.")


def _watch(report: Report, scanner: Scanner, params: Hokuyo.Params) -> None:
    print("\n  Seen from above, with the car's front at the top. Ctrl-C to stop.\n")
    for _ in report.pictures():
        distances = scanner.poll(1.0)
        if distances is not None:
            out = _module(scanner, params, distances)
            scan = out.get("scan")
            report.show(
                f"{picture(scan)}\n  {_summary(scan)}" if scan else f"  {out['hokuyo'].problem}"
            )


def _module(scanner: Scanner, params: Hokuyo.Params, distances: np.ndarray) -> dict:
    """What the car's own module makes of a scan."""
    return Hokuyo(params).look_at(distances, scanner, CarSpecs())


def _summary(scan: Scan) -> str:
    hit = scan.ranges < scan.max_range
    parts = [f"{name} {_toward(scan, angle)}" for name, angle in _NAMES]
    nearest = int(np.argmin(scan.ranges))
    side = "left" if scan.angles[nearest] > 0 else "right"
    turned = abs(math.degrees(scan.angles[nearest]))
    return (
        f"{', '.join(parts)}, nearest {scan.ranges[nearest]:.2f} m at {turned:.0f}° {side},"
        f" {100 * hit.mean():.0f}% of the beams hit something"
    )


def _toward(scan: Scan, degrees: float) -> str:
    around = np.abs(scan.angles - math.radians(degrees)) < math.radians(2)
    ranges = scan.ranges[around]
    ranges = ranges[ranges < scan.max_range]
    return f"{np.median(ranges):.2f} m" if ranges.size else "nothing"


def picture(scan: Scan) -> str:
    """The hits as text, seen from above. The car looks up."""
    hit = scan.ranges < scan.max_range
    ranges, angles = scan.ranges[hit], scan.angles[hit]
    far = max(float(np.quantile(ranges, 0.9)), 1.0) if ranges.size else 1.0
    size = far / (_HIGH // 2)  # meters per line. A character is half as wide as it is high
    rows = _HIGH // 2 - np.round(ranges * np.cos(angles) / size).astype(int)
    columns = _WIDE // 2 - np.round(ranges * np.sin(angles) / (size / 2)).astype(int)
    inside = (rows >= 0) & (rows < _HIGH) & (columns >= 0) & (columns < _WIDE)
    canvas = np.full((_HIGH, _WIDE), " ")
    canvas[rows[inside], columns[inside]] = "#"
    canvas[_HIGH // 2, _WIDE // 2] = "^"
    lines = "\n".join("  " + "".join(row).rstrip() for row in canvas)
    return f"{lines}\n  One line is {size:.2f} m."


def _explained(error: LinkError, address: str) -> tuple[str, ...]:
    host = address.removeprefix("tcp://").partition(":")[0]
    if error.reason == "missing":
        return str(error), "Is this the address of the LiDAR, or of something else?"
    try:
        ipaddress.IPv4Address(host)
    except ValueError:
        return (str(error),)
    what, todo = network.advice(network.look(host))
    return f"{error}: {what}", *todo
