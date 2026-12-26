"""Settings on disk: one TOML file per component, with optional named presets."""

from __future__ import annotations

import os
import threading
import tomllib
from pathlib import Path
from typing import Any, TypeVar

import tomlkit

from pyssarv.core.params import ParamError, ParamInfo, Params, describe

P = TypeVar("P", bound=Params)


class ConfigError(Exception):
    """A config file cannot be used."""


class ConfigStore:
    """Reads and writes the parameters kept in a folder.

    Top-level keys are the saved values. Each `[presets.<name>]` table holds another set.
    Anything missing keeps its default, so an absent file is fine.
    """

    def __init__(self, folder: str | Path) -> None:
        self.folder = Path(folder)
        self._lock = threading.Lock()

    def path(self, key: str) -> Path:
        return self.folder / f"{key}.toml"

    def load(self, key: str, type_: type[P], preset: str | None = None) -> P:
        values = self._read(key)
        presets = values.pop("presets", {})
        if preset is not None:
            if preset not in presets:
                raise ConfigError(f"{self.path(key)}: no preset called '{preset}'")
            values |= presets[preset]
        try:
            return type_.checked(values)
        except ParamError as error:
            raise ConfigError(f"{self.path(key)}: {error}") from None

    def presets(self, key: str) -> list[str]:
        return sorted(self._read(key).get("presets", {}))

    def save(self, key: str, params: Params, preset: str | None = None) -> Path:
        """Write the values, keeping the file's comments, order and other presets."""
        path = self.path(key)
        with self._lock:
            self._read(key)  # refuse to write over a file that cannot be read
            text = path.read_text(encoding="utf-8") if path.exists() else ""
            document = tomlkit.parse(text)
            if preset is not None:
                presets = document.setdefault("presets", tomlkit.table(is_super_table=True))
                table = presets.setdefault(preset, tomlkit.table())
            else:
                table = document
            explain = preset is None and not text
            for info in describe(params):
                if info.name not in table and explain:
                    table.add(tomlkit.comment(_explain(info)))
                table[info.name] = info.value
            _replace(path, tomlkit.dumps(document))
        return path

    def _read(self, key: str) -> dict[str, Any]:
        path = self.path(key)
        try:
            values = tomllib.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
            raise ConfigError(f"{path}: {error}") from None
        presets = values.get("presets", {})
        if not isinstance(presets, dict) or not all(isinstance(p, dict) for p in presets.values()):
            raise ConfigError(f"{path}: presets must be tables, such as [presets.wet]")
        return values


def _explain(info: ParamInfo) -> str:
    details = []
    if info.unit:
        details.append(info.unit)
    if info.min is not None and info.max is not None:
        details.append(f"{info.min:g} to {info.max:g}")
    if info.choices:
        details.append(" or ".join(str(choice) for choice in info.choices))
    text = info.help or info.name
    return f"{text} ({', '.join(details)})" if details else text


def _replace(path: Path, text: str) -> None:
    """Write through a temporary file, so a crash never leaves half a config."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".toml.tmp")
    temporary.write_text(text, encoding="utf-8", newline="\n")
    os.replace(temporary, path)
