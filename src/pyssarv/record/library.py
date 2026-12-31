"""The folder with the recordings."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from pathlib import Path

from pyssarv.record.file import ENDING
from pyssarv.record.info import METADATA, RecordError, RunInfo
from pyssarv.record.mcap import McapError, amend, read_index

_STILL_WRITTEN_S = 10.0  # since the last change of a file without an end


@dataclass(frozen=True)
class Run:
    """One file."""

    file: str
    size: int
    changed: float  # when, as a file system tells it
    info: RunInfo
    problem: str = ""  # why it cannot be read

    @property
    def growing(self) -> bool:
        """Whether it is still being recorded."""
        return not self.info.done and not self.problem and (
            abs(time.time() - self.changed) < _STILL_WRITTEN_S
        )  # fmt: skip


class Library:
    """Finds, names and deletes recordings. Everything here can be called from any thread."""

    def __init__(self, folder: str | Path = "recordings") -> None:
        self.folder = Path(folder)
        self._known: dict[tuple[str, int, int], Run] = {}
        self._lock = threading.Lock()

    def runs(self) -> list[Run]:
        """All of them, the newest first."""
        with self._lock:
            found = {}
            for path in self.folder.glob(f"*{ENDING}"):
                try:
                    stat = path.stat()
                except OSError:  # deleted since
                    continue
                key = path.name, stat.st_mtime_ns, stat.st_size
                found[key] = self._known.get(key) or _read(path, stat.st_size, stat.st_mtime)
            self._known = found
            return sorted(found.values(), key=lambda run: (run.info.recorded, run.file))[::-1]

    def path(self, file: str) -> Path:
        """Where a run is. Only files in the folder can be named."""
        path = self.folder / file
        if Path(file).name != file or path.suffix != ENDING or not path.is_file():
            raise RecordError(f"there is no recording '{file}'")
        return path

    def find(self, name: str) -> Path:
        """The run with this file name, the start of one, or the newest one with this name."""
        if name.endswith(ENDING) and Path(name).is_file():
            return Path(name)
        runs = self.runs()
        for same in (
            lambda run: name in (run.file, run.file.removesuffix(ENDING)),
            lambda run: run.info.name == name,
            lambda run: run.file.startswith(name),
        ):
            for run in runs:
                if name and same(run):
                    return self.folder / run.file
        raise RecordError(f"'{name}' is not in {self.folder}. To see what is: pyssarv runs list")

    def describe(self, file: str, name: str | None = None, note: str | None = None) -> None:
        """Change the name or the note of a run."""
        path, info = self._ended(file)
        if name is not None:
            info.name = name.strip()[:80]
        if note is not None:
            info.note = note.strip()[:2000]
        try:
            amend(path, METADATA, info.texts())
        except (McapError, OSError) as error:
            raise RecordError(f"{path}: {error}") from None

    def delete(self, file: str) -> None:
        path, _ = self._ended(file)
        try:
            path.unlink()
        except OSError as error:
            raise RecordError(f"{path} cannot be deleted: {error.strerror or error}") from None

    def _ended(self, file: str) -> tuple[Path, RunInfo]:
        """A run that is not being recorded any more."""
        path = self.path(file)
        stat = path.stat()
        run = _read(path, stat.st_size, stat.st_mtime)
        if run.growing:
            raise RecordError("it is still being recorded")
        return path, run.info


def _read(path: Path, size: int, changed: float) -> Run:
    info, problem = RunInfo(), ""
    try:
        with path.open("rb") as file:
            index = read_index(file)
        if METADATA not in index.metadata:
            raise McapError("this was not recorded by PySSARV")
        info = RunInfo.of(index.metadata[METADATA])
        if not info.done and index.chunks:
            info.end = max(one.end for one in index.chunks) / 1e9
            info.start = min(info.start, info.end)
    except (McapError, OSError, ValueError) as error:
        problem = str(error)
    return Run(path.name, size, changed, info, problem)
