"""The `pyssarv` command."""

from __future__ import annotations

import argparse
import contextlib
import getpass
import logging
import os
import platform
import signal
import socket
import sys
import threading
import time
import webbrowser
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal
from urllib.parse import quote

import numpy as np

from pyssarv import __version__, compute, demo
from pyssarv.car_specs import CarSpecsModule
from pyssarv.core import ConfigError, ConfigStore, ParamError, Params, Runtime, describe, param
from pyssarv.families import FAMILIES
from pyssarv.maps import MapError, MapFolder, TrackOptions, generate, import_track
from pyssarv.record.info import RecordError
from pyssarv.sim import PHYSICS, Simulation

if TYPE_CHECKING:
    from starlette.applications import Starlette

    from pyssarv.record.library import Library
    from pyssarv.web.access import Access


class Settings(Params):
    """Application settings, kept in `pyssarv.toml` in the config folder."""

    backend: Literal["auto", "numpy", "numba"] = param(
        "auto", help="What runs the heavy math. auto uses numba when it is installed."
    )
    name: str = param("", help="Shown on the page, to tell cars apart. Empty for the computer's.")
    port: int = param(8000, min=1, max=65535, help="Where the page is served.")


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
        args.settings = settings
        return args.run(args, store) or 0
    except (ConfigError, MapError, ParamError, RecordError, compute.BackendError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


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
        ("sim", _sim, "drive a simulated car in the browser"),
        ("car", _car, "drive a real car, on a stand or on the floor"),
        ("runs", _runs, "watch recordings in the browser, list them, repeat one, or try one again"),
        ("check", _check, "find and read the parts of a real car, without moving anything"),
        ("vesc", _vesc, "show, save and change the settings stored in a VESC"),
        ("fake", _fake, "a pretend VESC and LiDAR, to try the software of a car without one"),
        ("maps", _maps, "list the maps"),
        ("import-map", _import_map, "copy a map from a YAML file or an image"),
        ("generate-map", _generate_map, "make a random track and save it"),
        ("demo", _demo, "run two modules, retuning and swapping one live"),
        ("list", _list, "show the components available and their parameters"),
        ("info", _info, "show versions and the active backend"),
    ):
        command = commands.add_parser(name, parents=[common], help=about, description=about)
        command.set_defaults(run=run)
        add_options = _OPTIONS.get(name)
        if add_options:
            add_options(command)
    return parser


def _sim_options(command: argparse.ArgumentParser) -> None:
    _map_folder_option(command)
    _record_options(command)
    command.add_argument("--map", help="which map to start on (default: the first)")
    command.add_argument(
        "--physics", choices=PHYSICS.names(), default="single_track", help="how the car moves"
    )
    command.add_argument(
        "--stand", action="store_true",
        help="turn the wheels of a real car, which has to stand with them off the ground",
    )  # fmt: skip
    command.add_argument(
        "--lidar", nargs="?", const="", metavar="ADDRESS",
        help="show what a real LiDAR sees, with the car parked and its motor left alone",
    )  # fmt: skip
    _page_options(command)


def _car_options(command: argparse.ArgumentParser) -> None:
    command.add_argument(
        "--fake", nargs="?", const="", metavar="ADDRESS",
        help="with a pretend VESC and LiDAR, to try the gamepad and the page while nothing moves."
        " With an address, those of `pyssarv fake` on another computer",
    )  # fmt: skip
    _record_options(command)
    _page_options(command)


def _record_options(command: argparse.ArgumentParser) -> None:
    command.add_argument(
        "--record", nargs="?", const="", metavar="NAME",
        help="record from the first moment until the end",
    )  # fmt: skip
    _recordings_option(command)


def _recordings_option(command: argparse.ArgumentParser) -> None:
    command.add_argument(
        "--recordings", type=Path, default=Path("recordings"),
        help="folder of the recordings (default: ./recordings)",
    )  # fmt: skip


def _runs_options(command: argparse.ArgumentParser) -> None:
    command.add_argument(
        "action", nargs="?", choices=["show", "list", "repeat", "try"], default="show",
        help="show: open the page (default). list: print what there is. repeat: run one again, and"
        " say whether every value comes out the same. try: run it again from a moment on with other"
        " settings, as a new recording",
    )  # fmt: skip
    command.add_argument("name", nargs="?", help="for repeat and try: a file, or the name of a run")
    trying = command.add_argument_group("options for try")
    trying.add_argument(
        "--from", type=float, default=0.0, metavar="SECONDS", dest="moment",
        help="where it begins to be different. 0 is the start of the recording (default)",
    )  # fmt: skip
    trying.add_argument(
        "--switch",
        action="append",
        default=[],
        metavar="MODULE=ENTRY",
        help="use another one, such as driver=follow_gap. Can be repeated",
    )
    trying.add_argument(
        "--set",
        action="append",
        default=[],
        metavar="MODULE.SETTING=VALUE",
        dest="settings_again",
        help="such as driver.speed=3. Can be repeated",
    )
    trying.add_argument(
        "--alone", action="store_true",
        help="leave out what people did after that, and let the driver drive",
    )  # fmt: skip
    trying.add_argument(
        "--for", type=float, metavar="SECONDS", dest="lasts",
        help="how long. Otherwise it ends where the recording ends",
    )  # fmt: skip
    trying.add_argument("--laps", type=int, default=0, help="until so many laps are finished")
    _recordings_option(command)
    _page_options(command)


def _page_options(command: argparse.ArgumentParser) -> None:
    command.add_argument("--port", type=int, help="overrides the setting")
    command.add_argument(
        "--share", action="store_true", help="let other devices on the network open the page"
    )
    command.add_argument("--no-browser", action="store_true", help="do not open the page")


def _check_options(command: argparse.ArgumentParser) -> None:
    command.add_argument(
        "what",
        nargs="?",
        choices=["computer", "vesc", "lidar", "gamepad"],
        help="only this one, and go on showing what it measures (default: all)",
    )
    command.add_argument(
        "--address", help="the VESC's port or the LiDAR's address, in place of the setting"
    )
    command.add_argument(
        "--fake", metavar="ADDRESS", help="drive the car of `pyssarv fake` on another computer"
    )
    command.add_argument("--seconds", type=float, help="how long to show (default: until Ctrl-C)")


def _vesc_options(command: argparse.ArgumentParser) -> None:
    command.add_argument(
        "action",
        nargs="?",
        choices=["show", "backup", "compare", "restore", "set"],
        default="show",
        help="backup: save all settings in a file. compare: with a backup. restore: put a backup"
        " back. set: store what a car needs, or the values given (default: show)",
    )
    command.add_argument(
        "values",
        nargs="*",
        help="for set: such as timeout=150. For the others: the name of the backup (default: a"
        " new one, or the last one of this VESC)",
    )
    command.add_argument(
        "--cells", type=int, help="with set: fit the voltage limits to a battery with this many"
    )
    command.add_argument("--address", help="the VESC's port, in place of the setting")


def _fake_options(command: argparse.ArgumentParser) -> None:
    _map_folder_option(command)
    command.add_argument("--map", help="where the car drives (default: a generated track)")
    command.add_argument(
        "--share", action="store_true", help="let other computers on the network connect"
    )
    command.add_argument("--lidar-port", type=int, default=10940, help="(default: 10940)")
    command.add_argument("--vesc-port", type=int, default=10941, help="(default: 10941)")


def _import_options(command: argparse.ArgumentParser) -> None:
    _map_folder_option(command)
    command.add_argument("file", type=Path, help="a map's YAML file, or an image")
    command.add_argument("--name", help="what to call it (default: the file's name)")
    command.add_argument("--resolution", type=float, help="meters per pixel, for an image")
    command.add_argument(
        "--origin",
        type=float,
        nargs=2,
        metavar=("X", "Y"),
        help="where an image's lower left corner is (default: its middle is at 0, 0)",
    )


def _generate_options(command: argparse.ArgumentParser) -> None:
    _map_folder_option(command)
    command.add_argument("--name", help="what to call it (default: generated_<seed>)")
    for info in describe(TrackOptions):
        command.add_argument(
            f"--{info.name}",
            type=type(info.default),
            default=info.default,
            help=f"{info.help} (default: {info.default})",
        )


def _demo_options(command: argparse.ArgumentParser) -> None:
    command.add_argument(
        "--seconds", type=float, default=2.0, help="length of each part (default: 2)"
    )


def _map_folder_option(command: argparse.ArgumentParser) -> None:
    command.add_argument(
        "--maps", type=Path, default=Path("maps"), help="map folder (default: ./maps)"
    )


_OPTIONS = {
    "sim": _sim_options,
    "car": _car_options,
    "runs": _runs_options,
    "check": _check_options,
    "vesc": _vesc_options,
    "fake": _fake_options,
    "maps": _map_folder_option,
    "import-map": _import_options,
    "generate-map": _generate_options,
    "demo": _demo_options,
}


def _sim(args: argparse.Namespace, store: ConfigStore) -> None:
    looking = args.lidar is not None
    if looking and args.stand:
        raise ConfigError(
            "--lidar leaves the motor alone, so it does not go with --stand. For real wheels and"
            " a real LiDAR: pyssarv car"
        )
    if args.stand:
        from pyssarv.car.stand import Stand as Simulated
    elif looking:
        from pyssarv.car.look import Look as Simulated
    else:
        Simulated = Simulation
    maps = MapFolder(args.maps)
    chosen = args.map or (None if looking else next(iter(maps.names()), None))
    sim = Simulated(
        maps.load(chosen) if chosen else None,
        store=store,
        maps=args.maps,
        physics=args.physics,
        recordings=args.recordings,
    )
    if args.lidar:
        sim.runtime.slots["hokuyo"].tune(address=args.lidar)
    what, notes = f"simulation on {sim.track.name}", ()
    if args.stand:
        what = f"real wheels on the simulated {sim.track.name}"
        notes = (
            "REAL WHEELS TURN once you press Release on the page. Keep them off the ground.",
            "Space, closing the page and Ctrl-C stop them.",
        )
    elif looking:
        what = f"real LiDAR at {args.lidar or sim.runtime.slots['hokuyo'].params.address}"
        notes = ("The motor is left alone, so nothing moves.",)
    _serve(args, sim, what, notes)


def _car(args: argparse.Namespace, store: ConfigStore) -> None:
    from pyssarv.car.check.computer import devices
    from pyssarv.car.drive import READS_GAMEPADS, Car
    from pyssarv.car.link import LinkError

    how = [
        "On the page: Release, then W A S D, or hold H to let the driver drive. Space stops it.",
        "Closing the page lets go of its keys. Ctrl-C stops the car too.",
    ]
    if READS_GAMEPADS:
        how.insert(0, "On the car's gamepad: Start releases it. Hold the left bumper to drive by"
                      " hand, or the right one to let the driver drive. B stops it.")  # fmt: skip
    if args.fake is None:
        first = "REAL WHEELS TURN while somebody holds a button, once the car is released."
        car = Car(store, recordings=args.recordings)
        _serve(args, car, "real wheels and real LiDAR", (first, *how))
        return
    try:
        with devices(args.fake or None) as pretend:
            # Its own settings, so that an address of today is not used for the real car.
            own = ConfigStore(store.folder / "fake")
            car = Car(own, pretend, recordings=args.recordings)
            _serve(args, car, "a pretend car", ("Nothing real moves.", *how))
    except LinkError as error:
        raise ConfigError(f"the pretend car cannot be reached: {error}") from None


def _serve(args: argparse.Namespace, sim: Simulation, what: str, notes: Sequence[str] = ()) -> None:
    """Run it with its page, until Ctrl-C."""
    from pyssarv.web.server import Page

    @contextlib.contextmanager
    def running() -> Iterator[None]:
        path = None
        try:
            with sim.runtime:
                if args.record is not None:
                    path = sim.recorder.start(args.record)
                sim.recorder.wake()
                yield
        finally:
            if path:
                print(f"Recorded {path}")

    if args.record is not None:
        notes = (*notes, f"It is recorded until the end, in {args.recordings}.")
    what = f"{what}, with {compute.active_backend()}"
    _serve_page(args, lambda access, name: Page(sim, access, name).app, running(), what, notes)


def _serve_page(
    args: argparse.Namespace,
    make: Callable[[Access, str], Starlette],
    running: contextlib.AbstractContextManager[None],
    what: str,
    notes: Sequence[str] = (),
) -> None:
    """Serve pages while something runs, until Ctrl-C."""
    from pyssarv.web.access import Access, load_keys, network_address
    from pyssarv.web.serving import listen, make_server

    keys = load_keys(args.config) if args.share else None
    computer = socket.gethostname().removesuffix(".local")
    name = args.settings.name or computer
    port = args.port if args.port is not None else args.settings.port
    try:
        listening = listen("0.0.0.0" if keys else "127.0.0.1", port)
    except (OSError, OverflowError) as error:
        raise ConfigError(f"port {port} cannot be used ({error}). Try --port") from None
    port = listening.getsockname()[1]

    link = f"http://localhost:{port}/"
    print(f"{name}: {what}")
    if keys:
        shared = f"http://{network_address()}:{port}/"
        print(f"  to control  {shared}#key={quote(keys.control, safe='')}")
        print(f"  to watch    {shared}#key={quote(keys.watch, safe='')}")
        print(f"  {computer}.local may work in place of the address, if that is not reachable.")
        print("  Traffic is not encrypted. On a network you do not trust, use an SSH tunnel.")
        link += f"#key={quote(keys.control, safe='')}"
    else:
        print(f"  {link}")
        tunnel = _tunnel(port)
        if tunnel:
            print("  To see it on the computer that you came from, type this there:")
            print(f"    {tunnel}")
    for note in notes:
        print(note)
    print("Ctrl-C to quit.", flush=True)
    if not args.no_browser and _has_screen():
        threading.Timer(0.5, webbrowser.open, [link]).start()
    server = make_server(make(Access(keys), name))
    _end_well(server)
    with listening, running:
        server.run(sockets=[listening])


def _tunnel(port: int) -> str:
    """The command that brings the page to where this SSH session came from, if this is one."""
    connection = os.environ.get("SSH_CONNECTION", "").split()
    if len(connection) != 4:
        return ""
    *_, address, ssh_port = connection
    other_port = "" if ssh_port == "22" else f"-p {ssh_port} "
    return f"ssh -N -L {port}:localhost:{port} {other_port}{getpass.getuser()}@{address}"


def _has_screen() -> bool:
    """Whether a browser could be seen. Without a screen, some would take over the terminal."""
    if os.environ.get("SSH_CONNECTION"):
        return False
    screen = os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
    return sys.platform != "linux" or bool(screen)


def _end_well(server: Any) -> None:
    """Make `kill` and a lost SSH session end this as Ctrl-C does, so that the wheels brake."""
    if threading.current_thread() is not threading.main_thread():
        return

    def end(*_: object) -> None:
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, end)  # the server raises it again once it has stopped
    if hasattr(signal, "SIGHUP") and signal.getsignal(signal.SIGHUP) == signal.SIG_DFL:
        signal.signal(signal.SIGHUP, lambda *_: server.handle_exit(signal.SIGTERM, None))


def _runs(args: argparse.Namespace, store: ConfigStore) -> int:
    from pyssarv.record.library import Library

    library = Library(args.recordings)
    if args.name and args.action not in ("repeat", "try"):
        raise ConfigError(f"pyssarv runs {args.action} does not take a name")
    if args.action == "list":
        return _list_runs(library)
    if args.action == "repeat":
        if not args.name:
            raise ConfigError("which one? For example: pyssarv runs repeat NAME")
        return _repeat_run(library.find(args.name), args.backend)
    if args.action == "try":
        if not args.name:
            raise ConfigError("which one? For example: pyssarv runs try NAME --from 12.5")
        return _try_run(library.find(args.name), library.folder, args)
    from pyssarv.web.runs import Runs
    from pyssarv.web.serving import Door

    def make(access: Access, name: str) -> Starlette:
        return Runs(library, Door(access), name, config=store.folder).app

    what = f"{_count(len(library.runs()), 'recording')} in {library.folder}"
    _serve_page(args, make, contextlib.nullcontext(), what)
    return 0


def _list_runs(library: Library) -> int:
    runs = library.runs()
    if not runs:
        print(f"There are no recordings in {library.folder}. To make one: pyssarv sim --record")
    for run in runs:
        if run.problem:
            print(f"{run.file}\n    {run.problem}")
            continue
        info = run.info
        facts = [
            f"{info.end - info.start:.1f} s", f"{run.size / 1e6:.1f} MB", info.kind, info.map,
            info.driver, _count(info.laps, "lap"), _count(info.contacts, "contact"),
        ]  # fmt: skip
        if run.growing:
            facts.insert(0, "being recorded")
        elif not info.done:
            facts.append("cut off")
        print(f"{run.file}  {info.name}".rstrip())
        print(f"    {', '.join(fact for fact in facts if fact)}")
        if info.origin:
            print(f"    tried again from {info.tried_from:.1f} s of {info.origin}")
        for line in info.note.splitlines():
            print(f"    {line}")
    return 0


def _repeat_run(path: Path, backend: str | None) -> int:
    from pyssarv.record.recording import Recording
    from pyssarv.record.repeat import Repeat, use_same_backend

    with Recording(path) as recording:
        if not backend:
            use_same_backend(recording.info)
        result = Repeat(recording).run()
    print(f"{path.name}: {result.driven:.1f} s, repeated in {result.took:.1f} s")
    for slot, why in result.played_back.items():
        print(f"  {slot} was played back: {why}")
    for note in result.notes:
        print(f"  {note}")
    if result.identical:
        print(f"Identical: all {result.values} values are the same.")
        return 0
    print(f"{result.different} of {result.values} values differ. The first: {result.first}")
    return 1


def _try_run(path: Path, folder: Path, args: argparse.Namespace) -> int:
    from pyssarv.record.again import Other, try_again
    from pyssarv.record.measure import compare
    from pyssarv.record.recording import Recording
    from pyssarv.record.repeat import use_same_backend

    entries: dict[str, str] = {}
    settings: dict[str, dict[str, str]] = {}
    for text in args.switch:
        slot, equals, entry = text.partition("=")
        if not (slot and equals and entry):
            raise ConfigError(f"--switch {text}: it has to be like driver=follow_gap")
        entries[slot] = entry
    for text in args.settings_again:
        where, equals, value = text.partition("=")
        slot, dot, name = where.partition(".")
        if not (slot and dot and name and equals):
            raise ConfigError(f"--set {text}: it has to be like driver.speed=3")
        settings.setdefault(slot, {})[name] = value
    others = {
        slot: Other(entries.get(slot, ""), settings.get(slot, {}))
        for slot in dict.fromkeys((*entries, *settings))
    }
    with Recording(path) as before:
        if not args.backend:
            use_same_backend(before.info)
        tried = try_again(
            path, args.moment, others, args.alone, args.lasts, args.laps, folder=folder
        )
        with Recording(tried.path) as now:
            compared = compare(before, now)
    print(f"{path.name}, from {tried.since:.2f} s on, in {tried.took:.1f} s")
    for text in tried.changes or ["nothing changed"]:
        print(f"  {text}")
    for note in tried.notes:
        print(f"  {note}")
    if compared.rows:
        print(f"\n  In the same {compared.seconds:.1f} s{'then':>21}{'now':>9}")
    for row in compared.rows:
        name = f"{row.name}, {row.unit}" if row.unit else row.name
        print(f"  {name:<34}{row.before:>9.{row.digits}f}{row.now:>9.{row.digits}f}")
    for when, text in compared.moments:
        print(f"  {when:7.2f} s  {text}")
    print(f"\nRecorded {tried.path}")
    return 0


def _count(number: int, what: str) -> str:
    return f"{number} {what}{'' if number == 1 else 's'}"


def _check(args: argparse.Namespace, store: ConfigStore) -> int:
    from pyssarv.car import check
    from pyssarv.car.check import computer, gamepad, lidar, vesc
    from pyssarv.car.hokuyo import Hokuyo
    from pyssarv.car.vesc import Vesc

    if args.address and args.what not in ("vesc", "lidar"):
        raise ConfigError("--address needs to know of what: pyssarv check vesc, or lidar")
    if args.fake and args.what not in (None, "computer"):
        raise ConfigError("--fake is for pyssarv check computer")
    live = args.what not in (None, "computer") and (sys.stdout.isatty() or args.seconds)
    report = check.Report(live=bool(live), seconds=args.seconds or 0.0)
    wanted = [args.what] if args.what else ["computer", "vesc", "lidar", "gamepad"]
    motor, scanner = store.load("vesc", Vesc.Params), store.load("hokuyo", Hokuyo.Params)
    if args.address:
        motor = motor.changed({"port": args.address})
        scanner = scanner.changed({"address": args.address})
    try:
        for what in wanted:
            if what == "computer":
                computer.check(report, args.fake)
            elif what == "vesc":
                vesc.check(report, motor, store.load("car_specs", CarSpecsModule.Params))
            elif what == "lidar":
                lidar.check(report, scanner)
            else:
                gamepad.check(report)
    except KeyboardInterrupt:
        print()
    count = report.problems
    print(f"\n{count or 'No'} problem{'' if count == 1 else 's'} found.")
    return 1 if count else 0


def _vesc(args: argparse.Namespace, store: ConfigStore) -> int:
    from pyssarv.car.check.vesc import todo
    from pyssarv.car.link import LinkError
    from pyssarv.car.vesc import Vesc
    from pyssarv.car.vesc.console import Console
    from pyssarv.car.vesc.protocol import ProtocolError

    if args.cells is not None and (args.action != "set" or not 2 <= args.cells <= 24):
        raise ConfigError("--cells is for pyssarv vesc set, from 2 to 24")
    if args.action != "set" and len(args.values) > (args.action != "show"):
        raise ConfigError(f"pyssarv vesc {args.action} does not take {' '.join(args.values)}")
    motor = store.load("vesc", Vesc.Params)
    if args.address:
        motor = motor.changed({"port": args.address})
    car = store.load("car_specs", CarSpecsModule.Params)
    try:
        console = Console(motor, car, store.folder / "vesc_backups")
    except LinkError as error:
        raise ConfigError("\n  ".join((str(error), *todo(error.reason)))) from None
    name = args.values[0] if args.values else ""
    try:
        if args.action == "backup":
            return console.back_up(name)
        if args.action == "compare":
            return console.compare(name)
        if args.action == "restore":
            return console.restore(name)
        if args.action == "set":
            return console.set(args.values, args.cells)
        return console.show()
    except (LinkError, ProtocolError) as error:
        raise ConfigError(str(error)) from None
    finally:
        console.close()


def _fake(args: argparse.Namespace, store: ConfigStore) -> None:
    from pyssarv.car.fake import FakeCar
    from pyssarv.web.access import network_address

    track = MapFolder(args.maps).load(args.map) if args.map else generate()
    host = "0.0.0.0" if args.share else "127.0.0.1"
    try:
        car = FakeCar(track, host, args.lidar_port, args.vesc_port)
    except (OSError, OverflowError) as error:
        raise ConfigError(f"a port cannot be used ({error}). Is another one running?") from None
    with car:
        shown = network_address() if args.share else "127.0.0.1"
        print(f"A pretend car on {track.name}.")
        print(f"  LiDAR  {shown}:{car.lidar.port}")
        print(f"  VESC   tcp://{shown}:{car.vesc.port}")
        if args.share:
            print(f"On the car's computer: pyssarv check computer --fake {shown}")
        print("Ctrl-C to quit.", flush=True)
        while True:
            time.sleep(1.0)


def _maps(args: argparse.Namespace, store: ConfigStore) -> None:
    maps = MapFolder(args.maps)
    for name in maps.names():
        try:
            track = maps.load(name)
        except MapError as error:
            print(f"{name}: {error}")
            continue
        height, width = track.free.shape
        size = f"{width * track.resolution:.1f} x {height * track.resolution:.1f} m"
        print(f"{name}: {size}, {track.resolution:g} m per pixel")


def _import_map(args: argparse.Namespace, store: ConfigStore) -> None:
    track = import_track(args.file, args.name, args.resolution, args.origin)
    print(f"saved {MapFolder(args.maps).save(track)}")


def _generate_map(args: argparse.Namespace, store: ConfigStore) -> None:
    wanted = {info.name: getattr(args, info.name) for info in describe(TrackOptions)}
    track = generate(TrackOptions.checked(wanted), args.name)
    print(f"saved {MapFolder(args.maps).save(track)}")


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
