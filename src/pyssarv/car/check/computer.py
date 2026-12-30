"""Checks whether this computer keeps up. It drives a simulated car through the real protocols."""

from __future__ import annotations

import contextlib
import os
import platform
import re
import subprocess
import sys
import time
from collections.abc import Iterator

from pyssarv import __version__, compute
from pyssarv.car.check import Report
from pyssarv.car.fake import HARDWARE, VESC_PORT
from pyssarv.car.hokuyo import Hokuyo
from pyssarv.car.hokuyo.scanner import PORT as LIDAR_PORT
from pyssarv.car.link import LinkError
from pyssarv.car.vesc import Vesc
from pyssarv.car.vesc.board import Board
from pyssarv.car_specs import CarSpecsModule
from pyssarv.control import Control
from pyssarv.core import Runtime
from pyssarv.driver import DRIVER
from pyssarv.odometry import ODOMETRY

_SETTLES_S = 2.0
_DRIVES_S = 8.0
_SPEED = 2.0
_LATE_MS = 10.0  # 99 of 100 steps have to start sooner than this
_SHARE = 0.9  # of the rate that is wanted


def check(report: Report, fake: str | None = None) -> None:
    """Drive for some seconds, with fake devices on this computer or at an address."""
    report.title("This computer")
    report.good(
        f"PySSARV {__version__} on Python {platform.python_version()},"
        f" {platform.system()} {platform.machine()}, {os.cpu_count()} processors"
    )
    problem = compute.numba_problem()
    if problem:
        report.note(f"calculations run without numba, which is slower: {problem}")
    else:
        report.good(f"calculations run with {compute.active_backend()}")
    try:
        with _devices(fake) as (lidar, vesc):
            _only_a_fake(vesc)
            _drive(report, lidar, vesc)
    except LinkError as error:
        report.problem(
            f"the simulated car cannot be reached: {error}",
            *(("On the other computer, start: pyssarv fake --share",) if fake else ()),
        )


def build(lidar: str, vesc: str, speed: float) -> Runtime:
    """The modules of a car that follows a wall by itself, for a car that is not real."""
    runtime = Runtime()
    runtime.add("car_specs", CarSpecsModule)
    runtime.add("hokuyo", Hokuyo).tune(address=lidar)
    runtime.add("vesc", Vesc).tune(port=vesc, top_speed=speed)
    runtime.add("odometry", ODOMETRY, "sensored")
    runtime.add("control", Control)
    runtime.add("driver", DRIVER, "follow_wall").tune(mode="on", speed=speed, side="middle")
    return runtime


def _only_a_fake(vesc: str) -> None:
    """Refuse to drive anything that could be a real motor."""
    board = Board(vesc)
    hardware = board.firmware.hardware
    board.close()
    if hardware != HARDWARE:
        raise LinkError("wrong", f"{board.firmware} at {vesc} may be real, so it is left alone")


def _drive(report: Report, lidar: str, vesc: str) -> None:
    runtime = build(lidar, vesc, _SPEED)
    with runtime:
        time.sleep(_SETTLES_S)
        began, before, scans = runtime.now, runtime.read("telemetry"), runtime.read("scan")
        time.sleep(_DRIVES_S)
        after, statuses, seconds = runtime.read("telemetry"), runtime.status(), runtime.now - began
        last = runtime.read("scan")
        device = runtime.read("vesc")
    if not (before and after and scans and last):
        report.problem(
            "the simulated car did not answer", *(device.value.problem,) if device else ()
        )
        return
    rate = (last.count - scans.count) / seconds
    distance = after.value.distance - before.value.distance
    text = f"drove {distance:.1f} m in {seconds:.0f} s, with {rate:.0f} scans per second"
    if distance < _SHARE * _SPEED * seconds or rate < _SHARE * 40:
        report.problem(f"{text}. It should be {_SPEED * seconds:.0f} m with 40", *_slow())
    else:
        report.good(text)
    slow = [one for one in statuses if one.error or one.actual_hz < _SHARE * one.target_hz]
    for one in slow:
        reason = one.error or f"runs {one.actual_hz:.0f} times per second, not {one.target_hz:g}"
        report.problem(f"{one.slot} {reason}", *_slow())
    late = max(statuses, key=lambda one: one.late_ms.p99)
    text = f"steps start on time, 99% of them within {late.late_ms.p99:.1f} ms"
    if late.late_ms.p99 > _LATE_MS:
        report.problem(
            f"steps start late, up to {late.late_ms.p99:.0f} ms for {late.slot}", *_slow()
        )
    elif not slow:
        report.good(text)


def _slow() -> tuple[str, ...]:
    return ("Close other programs. On a Jetson, choose the highest power mode: sudo nvpmodel -m 0",)


@contextlib.contextmanager
def _devices(fake: str | None) -> Iterator[tuple[str, str]]:
    """The addresses of the LiDAR and the VESC, started here unless they run elsewhere."""
    if fake:
        yield f"{fake}:{LIDAR_PORT}", f"tcp://{fake}:{VESC_PORT}"
        return
    command = [sys.executable, "-m", "pyssarv", "fake", "--lidar-port", "0", "--vesc-port", "0"]
    process = subprocess.Popen(command, stdout=subprocess.PIPE, text=True)
    try:
        ports = []
        for line in process.stdout:
            ports += re.findall(r"127\.0\.0\.1:(\d+)", line)
            if len(ports) >= 2:
                break
        if len(ports) < 2:
            raise LinkError("missing", "the fake devices did not start")
        yield f"127.0.0.1:{ports[0]}", f"tcp://127.0.0.1:{ports[1]}"
    finally:
        process.terminate()
        process.wait(10)
        process.stdout.close()
