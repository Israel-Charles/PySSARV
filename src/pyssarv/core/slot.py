"""Slots: where a component is tuned and swapped while it is in use."""

from __future__ import annotations

import contextlib
import logging
import threading
from collections.abc import Callable
from typing import Any, Generic, TypeVar

from pyssarv.core.config import ConfigError, ConfigStore
from pyssarv.core.family import Family
from pyssarv.core.module import Component
from pyssarv.core.params import ParamError, Params, shared

C = TypeVar("C", bound=Component)
log = logging.getLogger(__name__)


class Slot(Generic[C]):
    """Holds one component of a family.

    `tune`, `switch`, `save` and `load` can be called from any thread. They check the request at
    once and raise if it is refused. The change itself happens when the thread using the
    component calls `update`, between two steps.
    """

    def __init__(
        self,
        name: str,
        family: Family[C],
        entry: str,
        store: ConfigStore | None = None,
        accept: Callable[[C], None] | None = None,
    ) -> None:
        self.name = name
        self.family = family
        self._store = store
        self._accept = accept or (lambda component: None)
        self._lock = threading.Lock()
        self._wanted: dict[str, Params] = {}  # latest values asked for, per entry
        self._next: tuple[str, C] | None = None
        self.entry = entry
        self.current: C = self._build(entry, self._params_of(entry))
        self._wanted[entry] = self.current.params

    @property
    def params(self) -> Params:
        """The values in use."""
        return self.current.params

    def tune(self, **changes: Any) -> Params:
        """Change some parameters. Returns the values that will apply from the next step."""
        with self._lock:
            entry = self._wanted_entry()
            self._wanted[entry] = self._wanted[entry].changed(changes)
            return self._wanted[entry]

    def switch(self, entry: str, params: Params | None = None) -> None:
        """Replace the component.

        Without `params`, it keeps the values it last had in this slot, or else the saved ones.
        Those declared as shared stay as they are now, if the new entry can have them. Switching
        to the entry already in use restarts it.
        """
        if params is None:
            with self._lock:
                now = shared(self._wanted[self._wanted_entry()])
            params = self._params_of(entry)
            for name in now.keys() & type(params).model_fields.keys():
                with contextlib.suppress(ParamError):
                    params = params.changed({name: now[name]})
        component = self._build(entry, params)
        with self._lock:
            self._next = (entry, component)
            self._wanted[entry] = component.params

    def save(self, preset: str | None = None) -> None:
        """Write the parameters to the config folder."""
        with self._lock:
            entry = self._wanted_entry()
            params = self._wanted[entry]
        self._config().save(self.family.config_key(entry), params, preset)

    def load(self, preset: str | None = None) -> Params:
        """Go back to the saved parameters, or to a preset."""
        with self._lock:
            entry = self._wanted_entry()
            key = self.family.config_key(entry)
            self._wanted[entry] = self._config().load(key, type(self._wanted[entry]), preset)
            return self._wanted[entry]

    def presets(self) -> list[str]:
        with self._lock:
            entry = self._wanted_entry()
        return self._config().presets(self.family.config_key(entry))

    def update(self, hand_over: bool = True) -> bool:
        """Apply what was asked for. Returns whether the component was replaced.

        Only the thread using the component may call this.
        """
        with self._lock:
            old, following, self._next = self.current, self._next, None
            if following:
                self.entry, self.current = following
            wanted = self._wanted[self.entry]
        if following:
            if hand_over:
                self.current.take_over(self._state_of(old))
            close(old, self.name)
        if wanted is not self.current.params:
            before, self.current.params = self.current.params, wanted
            self.current.params_changed(before)
        return following is not None

    def _wanted_entry(self) -> str:
        return self._next[0] if self._next else self.entry

    def _params_of(self, entry: str) -> Params:
        """The values an entry last had here, or else the saved ones, or else its defaults."""
        type_ = self.family.get(entry).Params
        if entry in self._wanted:
            return self._wanted[entry]
        return self._store.load(self.family.config_key(entry), type_) if self._store else type_()

    def _build(self, entry: str, params: Params) -> C:
        component = self.family.create(entry, params)
        self._accept(component)
        return component

    def _config(self) -> ConfigStore:
        if self._store is None:
            raise ConfigError(f"'{self.name}' has no config folder")
        return self._store

    def _state_of(self, component: C) -> dict[str, Any]:
        try:
            return component.hand_over()
        except Exception:
            log.exception("'%s' could not hand over its state", self.name)
            return {}


def close(component: Component, name: str) -> None:
    """Close a component. A failure is logged, so that it does not stop the others."""
    try:
        component.close()
    except Exception:
        log.exception("'%s' could not be closed", name)
