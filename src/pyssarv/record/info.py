"""What is known about a run without reading it."""

from __future__ import annotations

import dataclasses
import functools
import json
import os
import platform
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

import pyssarv
from pyssarv import compute

METADATA = "pyssarv"
BY_HAND = "by hand"


class RecordError(Exception):
    """Something cannot be recorded, or a recording cannot be used."""


@dataclass
class RunInfo:
    """Kept in the file, from its start on. The latest one counts."""

    name: str = ""
    note: str = ""
    recorded: str = ""  # date and time, with the time zone
    done: bool = False  # it was ended, and not cut off
    start: float = 0.0  # on the clock of the runtime, s
    end: float = 0.0
    kind: str = ""  # simulator, car, stand, look, or pretend car
    map: str = ""
    driver: str = ""  # who drove longest
    laps: int = 0
    contacts: int = 0
    distance: float = 0.0  # m
    top_speed: float = 0.0  # m/s
    marks: int = 0
    left_out: list[str] = field(default_factory=list)
    unrepeatable: str = ""  # why, if so
    version: str = ""
    commit: str = ""
    system: str = ""
    python: str = ""
    numpy: str = ""
    backend: str = ""

    def texts(self, done: bool | None = None) -> dict[str, str]:
        if done is not None:
            self.done = done
        values = dataclasses.asdict(self)
        return {k: v if isinstance(v, str) else json.dumps(v) for k, v in values.items()}

    @classmethod
    def of(cls, texts: Mapping[str, str]) -> RunInfo:
        info = cls()
        for one in dataclasses.fields(cls):
            if one.name not in texts:
                continue
            value: Any = texts[one.name]
            default = getattr(info, one.name)
            if not isinstance(default, str):
                value = json.loads(value)
                if isinstance(default, float) and type(value) is int:
                    value = float(value)
                if type(value) is not type(default):
                    raise ValueError(f"{one.name} is {value!r}")
            setattr(info, one.name, value)
        return info


def about_here() -> dict[str, str]:
    """The version and the computer. It says nothing about whose computer it is."""
    return {
        "version": pyssarv.__version__,
        "commit": _commit(),
        "system": f"{platform.system()} {platform.release()}, {platform.machine()},"
        f" {os.cpu_count()} threads",
        "python": platform.python_version(),
        "numpy": np.__version__,
        "backend": compute.active_backend(),
    }


@functools.cache
def _commit() -> str:
    """The commit of a development install, with a `+` if files were changed since."""
    root = Path(pyssarv.__file__).parents[2]
    if not (root / ".git").exists():
        return ""
    try:
        run = functools.partial(
            subprocess.run, cwd=root, capture_output=True, text=True, timeout=5, check=True
        )
        commit = run(["git", "rev-parse", "--short", "HEAD"]).stdout.strip()
        return commit + ("+" if run(["git", "status", "--porcelain", "src"]).stdout.strip() else "")
    except (OSError, subprocess.SubprocessError):
        return ""
