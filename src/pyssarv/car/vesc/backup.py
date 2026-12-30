"""All settings of a VESC in a file."""

from __future__ import annotations

import tomllib
import zlib
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import tomlkit

from pyssarv.car.vesc import settings
from pyssarv.car.vesc.protocol import Firmware, ProtocolError
from pyssarv.core import ConfigError

_WIDTH = 32  # bytes in a line


@dataclass(frozen=True)
class Backup:
    """The blocks of one VESC, by their kind."""

    firmware: Firmware
    blocks: dict[int, bytes]
    saved: datetime = field(default_factory=lambda: datetime.now().replace(microsecond=0))
    path: Path | None = None

    @property
    def name(self) -> str:
        return self.path.stem if self.path else ""

    def same_as(self, blocks: dict[int, bytes]) -> bool:
        try:
            return all(
                settings.differences(block, blocks[kind]) == ({}, 0)
                for kind, block in self.blocks.items()
            )
        except ProtocolError:
            return False


def save(folder: Path, firmware: Firmware, blocks: dict[int, bytes], name: str = "") -> Path:
    """Write a new file. Nothing is ever written over."""
    backup = Backup(firmware, blocks)
    if name and (Path(name).name != name or name.startswith(".")):
        raise ConfigError(f"'{name}' cannot be the name of a file")
    path = folder / f"{name}.toml" if name else _free(folder, f"{backup.saved:%Y-%m-%d_%H-%M-%S}")
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8", newline="\n") as file:
            file.write(_text(backup))
    except OSError as error:
        if isinstance(error, FileExistsError) and path.exists():
            raise ConfigError(f"there is already a backup called '{path.stem}'") from None
        raise ConfigError(f"{path} cannot be written ({error})") from None
    return path


def _free(folder: Path, name: str) -> Path:
    """A file of this name, or with a number behind it if there is one already."""
    path, number = folder / f"{name}.toml", 2
    while path.exists():
        path, number = folder / f"{name}_{number}.toml", number + 1
    return path


def load(path: Path) -> Backup:
    try:
        values = tomllib.loads(path.read_text(encoding="utf-8"))
        blocks = {}
        for kind, name in settings.BLOCKS.items():
            blocks[kind] = bytes((kind,)) + bytes.fromhex(values[name]["bytes"])
            if zlib.crc32(blocks[kind]) != values[name]["check"]:
                raise ConfigError(f"{path} is damaged, or was changed by hand")
        version = tuple(values["firmware"])
        firmware = Firmware(version, str(values["hardware"]), str(values["id"]))
        return Backup(firmware, blocks, values["saved"].replace(tzinfo=None), path)
    except FileNotFoundError:
        raise ConfigError(f"there is no backup {path}") from None
    except (KeyError, TypeError, AttributeError, ValueError, OSError) as error:
        raise ConfigError(f"{path} is not a backup of a VESC") from error


def newest(folder: Path, firmware: Firmware) -> Backup | None:
    """The last backup of this VESC."""
    found = []
    for path in folder.glob("*.toml"):
        try:
            backup = load(path)
        except ConfigError:
            continue
        if backup.firmware.id == firmware.id:
            found.append(backup)
    return max(found, key=lambda one: (one.saved, one.path.stat().st_mtime), default=None)


def _text(backup: Backup) -> str:
    document = tomlkit.document()
    document.add(tomlkit.comment(f"All settings of a {backup.firmware}."))
    document.add(tomlkit.comment("To put them back: pyssarv vesc restore <name of this file>"))
    document.add(tomlkit.comment("Only the bytes count. The values above them are for reading."))
    document["hardware"] = backup.firmware.hardware
    document["firmware"] = list(backup.firmware.version)
    document["id"] = backup.firmware.id
    document["saved"] = backup.saved
    for kind, name in settings.BLOCKS.items():
        block, table = backup.blocks[kind], tomlkit.table()
        for setting, value in settings.read(block).items():
            about = settings.SETTINGS[setting]
            table.add(tomlkit.comment(f"{about.tool}: {about.show(value)}"))
        rows = [block[at : at + _WIDTH].hex() for at in range(1, len(block), _WIDTH)]
        table["bytes"] = tomlkit.string("\n" + "\n".join(rows) + "\n", multiline=True)
        table["check"] = zlib.crc32(block)
        document[name] = table
    return tomlkit.dumps(document)
