"""What a pluggable part looks like."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, ClassVar

from pyssarv.core.params import ModuleParams, Params
from pyssarv.core.topic import Inputs


class Component:
    """A pluggable part with parameters.

    A new component is built outside the running loop, so slow work such as compiling or
    loading files belongs in `__init__`.
    """

    Params: ClassVar[type[Params]] = Params

    def __init__(self, params: Params | None = None) -> None:
        self.params: Any = self.Params() if params is None else params

    def params_changed(self, old: Any) -> None:
        """Called after `self.params` changes. Rebuild whatever was computed from it."""

    def hand_over(self) -> dict[str, Any]:
        """State to pass on when another component of the family replaces this one."""
        return {}

    def take_over(self, state: Mapping[str, Any]) -> None:
        """Receive the state of the component this one replaces. Ignore unknown keys."""

    def close(self) -> None:
        """Let go of ports, connections and files.

        Called when another component takes over, after a failure, and when the runtime stops, so
        it can be called twice. The runtime can start again: open them in `step`, not in `__init__`.
        """


class Module(Component):
    """A component that runs at a set rate, reading and writing topics.

    `inputs` and `outputs` map topic names to message types. A module has no thread or clock
    of its own, so it can be stepped by hand, in a test, or by a `Runtime`.
    """

    Params: ClassVar[type[Params]] = ModuleParams
    inputs: ClassVar[Mapping[str, type]] = {}
    outputs: ClassVar[Mapping[str, type]] = {}
    # It reads or moves something real. When a recorded run is repeated, such a module is left
    # out, and what it wrote is taken from the recording.
    outside: ClassVar[bool] = False

    def step(self, inputs: Inputs, now: float) -> Mapping[str, Any] | None:
        """Do one step at time `now`, in seconds. Return the topics to write."""
        raise NotImplementedError
