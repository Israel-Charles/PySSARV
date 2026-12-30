"""Finds and reads the parts of a car, and says what to do about each problem. Nothing moves."""

from __future__ import annotations

import sys
import time
from collections.abc import Iterator
from dataclasses import dataclass, field

LIVE_S = 0.1  # between two pictures


@dataclass
class Report:
    """Prints what is found, and keeps count of the problems."""

    problems: int = 0
    live: bool = False  # go on showing what is measured
    seconds: float = 0.0  # for how long, or until Ctrl-C if 0
    _lines: int = field(default=0, repr=False)

    def title(self, text: str) -> None:
        print(f"\n{text}", flush=True)

    def good(self, text: str) -> None:
        print(f"  ok       {text}", flush=True)

    def note(self, text: str, *todo: str) -> None:
        self._say("note", text, todo)

    def problem(self, text: str, *todo: str) -> None:
        """Something that has to be fixed, and what to type or do for that."""
        self.problems += 1
        self._say("PROBLEM", text, todo)

    def pictures(self) -> Iterator[float]:
        """The seconds since the start, again and again until the time is up."""
        began = time.monotonic()
        self._lines = 0
        while not self.seconds or time.monotonic() - began < self.seconds:
            yield time.monotonic() - began
            time.sleep(LIVE_S)

    def show(self, text: str) -> None:
        """Show this in place of what was shown last, or below it when not in a terminal."""
        if sys.stdout.isatty() and self._lines:
            print(f"\x1b[{self._lines}A\x1b[J", end="")
        print(text, flush=True)
        self._lines = text.count("\n") + 1

    def _say(self, kind: str, text: str, todo: tuple[str, ...]) -> None:
        print(f"  {kind:7}  {text}")
        for line in todo:
            print(f"           {line}")
        sys.stdout.flush()
