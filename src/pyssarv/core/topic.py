"""Topics: named values with one writer and any number of readers."""

from __future__ import annotations

import math
import threading
from collections.abc import Mapping
from typing import Any, NamedTuple


class WiringError(Exception):
    """Topics are connected in a way that cannot work."""


class Stamped(NamedTuple):
    """A value with the time it was written and how many writes came before and with it."""

    value: Any
    time: float
    count: int


class Topic:
    """Holds the latest value written.

    A write replaces one reference, so readers never wait and never see half a value. Do not
    change a value after writing it: readers share the same object.
    """

    def __init__(self, name: str, type_: type) -> None:
        self.name = name
        self.type = type_
        self.writer: str | None = None
        self.latest: Stamped | None = None

    def write(self, value: Any, now: float) -> Stamped:
        if not isinstance(value, self.type):
            raise TypeError(
                f"topic '{self.name}' takes {self.type.__name__}, got {type(value).__name__}"
            )
        count = self.latest.count + 1 if self.latest else 1
        self.latest = stamped = Stamped(value, now, count)
        return stamped


class Bus:
    """Every topic in a runtime."""

    def __init__(self) -> None:
        self._topics: dict[str, Topic] = {}
        self._lock = threading.Lock()

    def reader(self, name: str, type_: type) -> Topic:
        """The topic called `name`, created if it is new."""
        with self._lock:
            return self._topic(name, type_)

    def writer(self, name: str, type_: type, owner: str) -> Topic:
        """The topic called `name`, reserved for `owner` to write."""
        with self._lock:
            topic = self._topic(name, type_)
            if topic.writer not in (None, owner):
                raise WiringError(
                    f"'{owner}' cannot write topic '{name}': '{topic.writer}' already does"
                )
            topic.writer = owner
            return topic

    def topics(self) -> dict[str, Topic]:
        with self._lock:
            return dict(self._topics)

    def _topic(self, name: str, type_: type) -> Topic:
        topic = self._topics.setdefault(name, Topic(name, type_))
        if topic.type is not type_:
            raise WiringError(f"topic '{name}' carries {topic.type.__name__}, not {type_.__name__}")
        return topic


class Inputs(Mapping[str, Any]):
    """The latest value of each input topic, all taken at the start of a step.

    A topic nobody has written yet reads as `None`.
    """

    def __init__(
        self,
        latest: Mapping[str, Stamped | None],
        now: float,
        seen: Mapping[str, int] | None = None,
    ) -> None:
        self._latest = latest
        self._now = now
        self._seen = seen or {}

    @classmethod
    def of(cls, now: float = 0.0, **values: Any) -> Inputs:
        """Inputs written at `now`, for stepping a module by hand."""
        return cls({name: Stamped(value, now, 1) for name, value in values.items()}, now)

    def __getitem__(self, name: str) -> Any:
        stamped = self._latest[name]
        return None if stamped is None else stamped.value

    def __iter__(self):
        return iter(self._latest)

    def __len__(self) -> int:
        return len(self._latest)

    def age(self, name: str) -> float:
        """Seconds since the topic was written, or infinity if it never was."""
        stamped = self._latest[name]
        return math.inf if stamped is None else self._now - stamped.time

    def is_new(self, name: str) -> bool:
        """Whether the topic was written since the previous step."""
        stamped = self._latest[name]
        return stamped is not None and stamped.count != self._seen.get(name, 0)
