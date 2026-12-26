"""The `pyssarv` command."""

from __future__ import annotations

import argparse
import logging
import platform
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

import numpy as np

from pyssarv import __version__, compute, demo
from pyssarv.core import ConfigError, ConfigStore, Params, Runtime, describe, param
from pyssarv.demo.signals import SIGNALS

FAMILIES = (SIGNALS,)


class Settings(Params):
    """Application settings, kept in `pyssarv.toml` in the config folder."""

    backend: Literal["auto", "numpy", "numba"] = param(
        "auto", help="What runs the heavy maths. auto uses numba when it is installed."
    )


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )
    logging.getLogger("numba").setLevel(logging.WARNING)
    store = ConfigStore(args.config)
    try:
        settings = store.load("pyssarv", Settings)
        compute.use_backend(args.backend or settings.backend)
        args.run(args, store)
    except (ConfigError, compute.BackendError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


def _parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--config", type=Path, default=Path("config"), help="settings folder (default: ./config)"
    )
    common.add_argument(
        "--backend", choices=["auto", "numpy", "numba"], help="overrides the setting"
    )
    common.add_argument("-v", "--verbose", action="store_true", help="show more messages")

    parser = argparse.ArgumentParser(prog="pyssarv", description=__doc__)
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(required=True, metavar="command")
    for name, run, about in (
        ("demo", _demo, "run two modules, retuning and swapping one live"),
        ("list", _list, "show the components available and their parameters"),
        ("info", _info, "show versions and the active backend"),
    ):
        command = commands.add_parser(name, parents=[common], help=about, description=about)
        command.set_defaults(run=run)
        if run is _demo:
            command.add_argument(
                "--seconds", type=float, default=2.0, help="length of each part (default: 2)"
            )
    return parser


def _info(args: argparse.Namespace, store: ConfigStore) -> None:
    problem = compute.numba_problem()
    print(f"pyssarv  {__version__}")
    print(f"python   {platform.python_version()} on {platform.system()} {platform.machine()}")
    print(f"numpy    {np.__version__}")
    print(f"numba    {'available' if problem is None else problem}")
    print(f"backend  {compute.active_backend()}")
    print(f"config   {store.folder.resolve()}")


def _list(args: argparse.Namespace, store: ConfigStore) -> None:
    for family in FAMILIES:
        print(family.name)
        for name in family.names():
            print(f"  {name}: {family.about(name)}")
            for info in describe(family.get(name).Params):
                limits = "" if info.min is None else f" [{info.min:g} to {info.max:g}]"
                unit = f" {info.unit}" if info.unit else ""
                print(f"    {info.name} = {info.value}{unit}{limits}  {info.help}")
        for name, reason in family.failed.items():
            print(f"  {name}: failed to load ({reason})")


def _demo(args: argparse.Namespace, store: ConfigStore) -> None:
    runtime = demo.build(store)
    signal = runtime.slots["signal"]
    print(f"Backend: {compute.active_backend()}. '.' is the signal, 'O' is the filtered signal.")
    with runtime:
        _watch(runtime, args.seconds, "a sine wave at its set rate")
        signal.tune(noise=0.3)
        _watch(runtime, args.seconds, "noise turned up while running")
        signal.tune(rate_hz=200.0, amplitude=0.6)
        _watch(runtime, args.seconds, "rate and amplitude changed while running")
        signal.switch("square")
        signal.tune(noise=0.3)
        _watch(runtime, args.seconds, "swapped for a square wave while running")


def _watch(runtime: Runtime, seconds: float, title: str) -> None:
    print(f"\n{title}")
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        time.sleep(0.1)
        line = [" "] * 61
        for topic, mark in (("signal", "."), ("filtered", "O")):
            stamped = runtime.read(topic)
            if stamped:
                line[round(30 + 20 * max(-1.5, min(1.5, stamped.value)))] = mark
        print(f"{runtime.now:5.1f} s |{''.join(line)}|")
    for status in runtime.status():
        print(
            f"  {status.slot:7} {status.entry:7} {status.state:8}"
            f" {status.actual_hz:6.1f} of {status.target_hz:g} Hz,"
            f" late by {status.late_ms.median:.2f} ms (99%: {status.late_ms.p99:.2f}),"
            f" step takes {status.step_ms.median:.3f} ms"
        )
