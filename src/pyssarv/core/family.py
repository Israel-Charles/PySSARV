"""Families: interchangeable components, picked by name."""

from __future__ import annotations

import importlib
import logging
import pkgutil
import threading
from collections.abc import Callable
from importlib.metadata import entry_points
from typing import Generic, TypeVar

from pyssarv.core.module import Component
from pyssarv.core.params import ParamError, Params, describe

C = TypeVar("C", bound=Component)
log = logging.getLogger(__name__)


class UnknownEntry(LookupError):
    """A family has no usable entry with that name."""


class Family(Generic[C]):
    """A set of components that can replace each other.

    Entries come from every file in `package`, and from installed packages that declare an
    entry point in the group `pyssarv.<family name>`. A file that fails to import is listed in
    `failed` and does not affect the others.
    """

    def __init__(self, name: str, base: type[C], package: str | None = None) -> None:
        _check_name(name)
        self.name = name
        self.base = base
        self.failed: dict[str, str] = {}
        self._package = package
        self._entries: dict[str, type[C]] = {}
        self._loaded = False
        self._lock = threading.RLock()

    @classmethod
    def single(cls, name: str, component: type[C]) -> Family[C]:
        """A family with one entry, for a part that has no alternatives."""
        family = cls(name, component)
        family.register(name)(component)
        return family

    def register(self, name: str) -> Callable[[type[C]], type[C]]:
        """Class decorator that adds a component under `name`."""
        _check_name(name)

        def add(component: type[C]) -> type[C]:
            if not issubclass(component, self.base):
                raise TypeError(f"{component.__name__} is not a {self.base.__name__}")
            if name in self._entries:
                other = self._entries[name]
                raise ValueError(
                    f"{self.name} '{name}' is already {other.__module__}.{other.__name__}"
                )
            if any(info.name == "presets" for info in describe(component.Params)):
                raise ValueError("a parameter cannot be called 'presets'")
            self._entries[name] = component
            return component

        return add

    def names(self) -> list[str]:
        self._load()
        return sorted(self._entries)

    def get(self, name: str) -> type[C]:
        self._load()
        if name in self._entries:
            return self._entries[name]
        if name in self.failed:
            raise UnknownEntry(f"{self.name} '{name}' failed to load: {self.failed[name]}")
        known = ", ".join(sorted(self._entries)) or "none"
        raise UnknownEntry(f"no {self.name} called '{name}' (available: {known})")

    def create(self, name: str, params: Params | None = None) -> C:
        component = self.get(name)
        if params is not None and not isinstance(params, component.Params):
            raise ParamError(f"these parameters are not for {self.name} '{name}'")
        return component(params)

    def about(self, name: str) -> str:
        """The first line of the component's docstring."""
        return (self.get(name).__doc__ or "").strip().partition("\n")[0]

    def config_key(self, name: str) -> str:
        """Where the component's settings live in the config folder."""
        return name if name == self.name else f"{self.name}/{name}"

    def _load(self) -> None:
        with self._lock:
            if self._loaded:
                return
            self._loaded = True
            if self._package:
                package = importlib.import_module(self._package)
                for file in pkgutil.iter_modules(package.__path__):
                    if not file.name.startswith("_"):
                        path = f"{self._package}.{file.name}"
                        self._try(file.name, lambda path=path: importlib.import_module(path))
            for point in entry_points(group=f"pyssarv.{self.name}"):
                self._try(point.name, point.load)

    def _try(self, name: str, load: Callable[[], object]) -> None:
        try:
            load()
        except Exception as error:
            self.failed[name] = f"{type(error).__name__}: {error}"
            log.exception("%s '%s' failed to load", self.name, name)


def _check_name(name: str) -> None:
    if not (name.isidentifier() and name == name.lower()):
        raise ValueError(f"'{name}' must be lowercase letters, digits and underscores")
