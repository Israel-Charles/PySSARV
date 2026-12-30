"""`pyssarv vesc`: shows, saves and changes the settings stored in a VESC.

It asks before each change, saves what the VESC had, and restarts it to see that it was kept.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from pathlib import Path

from pyssarv.car.link import LinkError
from pyssarv.car.vesc import Vesc, backup, protocol, settings
from pyssarv.car.vesc.board import Board, find
from pyssarv.car_specs import CarSpecs
from pyssarv.core import ConfigError

_BACK_S = 40.0  # until a VESC that restarts has to answer again
_GONE_S = 0.5  # until its port has gone
_STILL = 0.05  # m/s
_TURNED_OFF = 0.01  # the part of the voltage that a motor at rest gets


class Console:
    """The commands for one VESC. Backups are kept in `folder`."""

    def __init__(self, params: Vesc.Params, car: CarSpecs, folder: Path) -> None:
        self._params, self._folder = params, folder
        self._fastest = params.erpm_per_mps * max(car.max_acceleration, car.max_braking)
        self._port = find(params.port)
        self._board = Board(self._port)

    def close(self) -> None:
        self._board.close()

    def show(self) -> int:
        blocks = self._read()
        found = _all(blocks)
        better = settings.for_a_car(found, self._fastest)
        print(f"{self._board.firmware}, on {self._port}\n")
        rows = [("setting", "now", "for a car", "in VESC Tool")]
        for name, about in settings.SETTINGS.items():
            wanted = about.show(better[name]) if name in better else ""
            rows.append((name, about.show(found[name]), wanted, about.tool))
        _table(rows)
        print()
        if better:
            print("To store what is under 'for a car': pyssarv vesc set")
        else:
            print("These settings suit a car.")
        print("To store one of them:               pyssarv vesc set timeout=150")
        return 0

    def back_up(self, name: str = "") -> int:
        path = backup.save(self._folder, self._board.firmware, self._read(), name)
        print(f"Saved all settings of the VESC: {path}")
        return 0

    def compare(self, which: str = "") -> int:
        saved, blocks = self._backup(which), self._read()
        self._same_firmware(saved, blocks)
        print(f"Compared with the backup {saved.name}, from {saved.saved:%Y-%m-%d %H:%M}:\n")
        if not _changes(saved.blocks, blocks, ("setting", "backup", "now")):
            print("  Nothing differs.")
        return 0

    def restore(self, which: str = "") -> int:
        saved, blocks = self._backup(which), self._read()
        self._same_firmware(saved, blocks)
        print(f"From the backup {saved.name}, of {saved.saved:%Y-%m-%d %H:%M}:\n")
        if saved.firmware.id != self._board.firmware.id:
            print("  It is of another VESC. What was measured for its motor comes along.\n")
        return self._store(blocks, lambda now: settings.restored(saved.blocks[now[0]], now))

    def set(self, texts: Sequence[str] = (), cells: int | None = None) -> int:
        blocks = self._read()
        found = _all(blocks)
        try:
            values = settings.parse(texts)
        except ValueError as error:
            raise ConfigError(str(error)) from None
        if cells is not None:
            values |= self._limits(cells)
        if not texts and cells is None:
            values = settings.for_a_car(found, self._fastest)
        result = found | values
        if result["cut_start"] <= result["cut_end"]:
            raise ConfigError("cut_start has to be higher than cut_end")

        def new(now: bytes) -> bytes:
            ours = settings.read(now)
            return settings.changed(now, **{k: v for k, v in values.items() if k in ours})

        return self._store(blocks, new)

    def _limits(self, cells: int) -> dict[str, float]:
        """The limits for a battery with this many cells."""
        voltage = self._values().battery_voltage
        lowest, highest = cells * settings.CELL_END, cells * settings.CELL_FULL
        if voltage > highest * 1.02:
            raise ConfigError(
                f"the battery has {voltage:.1f} V, more than {cells} cells can have ({highest:g} V)"
            )
        if voltage < lowest:
            print(f"The battery has {voltage:.1f} V. {cells} cells are empty at {lowest:g} V, and"
                  " are damaged below that.\n")  # fmt: skip
        return {"cut_start": round(cells * settings.CELL_START, 1), "cut_end": lowest}

    def _store(self, blocks: dict[int, bytes], new: Callable[[bytes], bytes]) -> int:
        """Show what changes, ask, save what is there, store, and see that it was kept."""
        wanted = {kind: new(block) for kind, block in blocks.items()}
        if not _changes(blocks, wanted, ("setting", "now", "new")):
            print("  Nothing to change.")
            return 0
        print("\nThe VESC restarts after that. Leave the battery and the cable connected.")
        try:
            answer = input("Store this in the VESC? [y/N] ")
        except EOFError:
            answer = ""
            print()
        if answer.strip().lower() not in ("y", "yes"):
            print("Nothing was changed.")
            return 1
        blocks = self._read()  # some time has gone by
        wanted = {kind: new(block) for kind, block in blocks.items()}
        self._stands()
        before = self._saved(blocks)
        print(f"  saved what it had: {before}", flush=True)
        for kind, block in wanted.items():
            if settings.differences(blocks[kind], block) != ({}, 0):
                self._board.store(block)
        used = self._read()
        print("  stored. It restarts now, which can take 15 s", flush=True)
        try:
            self._restart()
        except LinkError as error:
            raise LinkError(
                error.reason,
                f"the VESC took the settings, but {error}. Switch its battery off and on, then see"
                f" what it kept: pyssarv vesc compare {before.stem}",
            ) from error
        good = self._judge(wanted, used, self._read())
        print(f"To go back to what it had: pyssarv vesc restore {before.stem}")
        return 0 if good else 1

    def _judge(
        self, wanted: dict[int, bytes], used: dict[int, bytes], kept: dict[int, bytes]
    ) -> bool:
        """Compare what was wanted, what it had before the restart, and what it has after it."""
        if _same(wanted, kept):
            print("Done. The VESC still has these settings after the restart.")
            return True
        if _same(used, kept):
            print("PROBLEM: the VESC took other values for some of it:\n")
        else:
            print("PROBLEM: the VESC did not keep all of it:\n")
        _changes(wanted, kept, ("setting", "wanted", "now"))
        print()
        return False

    def _restart(self) -> None:
        self._board.restart()
        time.sleep(_GONE_S)
        until = time.monotonic() + _BACK_S
        while True:
            try:
                self._board = Board(find(self._params.port))
                return
            except LinkError as error:
                if time.monotonic() > until:
                    raise LinkError("missing", "it did not come back after its restart") from error
            time.sleep(0.1)

    def _read(self) -> dict[int, bytes]:
        blocks = self._board.blocks()
        if not all(map(settings.known, blocks.values())):
            raise ConfigError(
                f"the layout of the settings in {self._board.firmware} is not known, so only VESC"
                " Tool can change them"
            )
        return blocks

    def _values(self) -> protocol.Values:
        for _ in range(3):
            answer = self._board.ask(protocol.VALUES)
            if answer:
                return protocol.values(answer[protocol.VALUES])
        raise LinkError("silent", "the VESC does not tell what it measures")

    def _stands(self) -> None:
        values = self._values()
        speed = values.erpm / self._params.erpm_per_mps
        if abs(speed) > _STILL or abs(values.duty) > _TURNED_OFF:
            raise ConfigError("the motor turns, so nothing was stored. Let it stand still first")

    def _saved(self, blocks: dict[int, bytes]) -> Path:
        """A backup of what the VESC has: a new one, or the last one if it is the same."""
        last = backup.newest(self._folder, self._board.firmware)
        if last and last.path and last.same_as(blocks):
            return last.path
        return backup.save(self._folder, self._board.firmware, blocks)

    def _backup(self, which: str) -> backup.Backup:
        if which:
            given = Path(which)
            in_folder = self._folder / f"{which}.toml"
            return backup.load(given if given.suffix == ".toml" else in_folder)
        last = backup.newest(self._folder, self._board.firmware)
        if last is None:
            raise ConfigError(f"no backup of this VESC in {self._folder}. Make one with:"
                              " pyssarv vesc backup")  # fmt: skip
        return last

    def _same_firmware(self, saved: backup.Backup, blocks: dict[int, bytes]) -> None:
        for kind, block in blocks.items():
            if len(block) != len(saved.blocks[kind]) or block[:5] != saved.blocks[kind][:5]:
                raise ConfigError(
                    f"the backup {saved.name} is of firmware {_version(saved.firmware)}, and the"
                    f" VESC has {_version(self._board.firmware)}. Their settings do not fit each"
                    " other. pyssarv vesc set stores what a car needs"
                )


def _version(firmware: protocol.Firmware) -> str:
    return "{}.{:02d}".format(*firmware.version)


def _all(blocks: dict[int, bytes]) -> dict[str, float]:
    return {
        name: value for block in blocks.values() for name, value in settings.read(block).items()
    }


def _same(one: dict[int, bytes], other: dict[int, bytes]) -> bool:
    return all(settings.differences(one[kind], other[kind]) == ({}, 0) for kind in one)


def _changes(old: dict[int, bytes], new: dict[int, bytes], titles: tuple[str, str, str]) -> bool:
    """Print what differs. Returns whether something does."""
    rows, others = [], []
    for kind, block in old.items():
        named, count = settings.differences(block, new[kind])
        for name, (before, after) in named.items():
            about = settings.SETTINGS[name]
            rows.append((name, about.show(before), about.show(after)))
        if count:
            others.append(f"  Other {settings.BLOCKS[kind]} settings differ too, in {count} bytes.")
    if rows:
        _table([titles, *rows])
    for line in others:
        print(line)
    return bool(rows or others)


def _table(rows: list[tuple[str, ...]]) -> None:
    widths = [max(map(len, column)) for column in zip(*rows, strict=True)]
    for row in rows:
        cells = (cell.ljust(width) for cell, width in zip(row, widths, strict=True))
        print(("  " + "   ".join(cells)).rstrip())
