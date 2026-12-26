"""The switch between NumPy and numba.

A kernel is a slow calculation written twice: once with NumPy, and once as a plain loop for
numba to compile. Calling it runs the version for the active backend.

    @kernel
    def total(values):
        return values.sum()

    @total.loop
    def _(values):
        result = 0.0
        for value in values:
            result += value
        return result
"""

from __future__ import annotations

import functools
import inspect
import logging
import platform
import sys
from collections.abc import Callable
from types import ModuleType
from typing import Any, Literal

log = logging.getLogger(__name__)

Backend = Literal["auto", "numpy", "numba"]

_active: str | None = None


class BackendError(RuntimeError):
    """The requested backend cannot be used."""


def use_backend(name: Backend = "auto") -> str:
    """Choose the backend and return the one now active. `auto` takes numba if it works."""
    global _active
    if name not in ("auto", "numpy", "numba"):
        raise BackendError(f"unknown backend '{name}' (use auto, numpy or numba)")
    problem = None if name == "numpy" else numba_problem()
    if name == "numba" and problem:
        raise BackendError(f"numba cannot be used: {problem}")
    _active = "numpy" if name == "numpy" or problem else "numba"
    log.info("backend: %s", _active)
    return _active


def active_backend() -> str:
    """The backend in use, chosen automatically if nobody chose one."""
    return _active or use_backend("auto")


@functools.cache
def numba_problem() -> str | None:
    """Why numba cannot be used here, or `None` if it can."""
    try:
        _numba()
    except ModuleNotFoundError as error:
        return _how_to_install() if error.name == "numba" else str(error)
    except ImportError as error:  # for example, a NumPy version it does not support
        return str(error)
    return None


def _how_to_install() -> str:
    intel_mac = sys.platform == "darwin" and platform.machine() == "x86_64"
    if intel_mac and sys.version_info >= (3, 14):
        return "Intel Macs need Python 3.13 or older for it"
    return 'it is not installed (pip install "pyssarv[fast]")'


def _numba() -> ModuleType:
    import numba

    return numba


def _compile(loop: Callable[..., Any]) -> Callable[..., Any]:
    """Compile with numba, and keep the result on disk for the next run where possible."""
    njit = functools.partial(_numba().njit, nogil=True)  # nogil lets other modules run meanwhile
    if inspect.getmodule(loop) is None:  # numba could save this, but not load it again
        return njit()(loop)
    try:
        return njit(cache=True)(loop)
    except RuntimeError:  # typed into a session, so there is no file to save next to
        return njit()(loop)


class Kernel:
    """A calculation with a NumPy version and, optionally, a loop for numba."""

    def __init__(self, function: Callable[..., Any]) -> None:
        self._numpy = function
        self._loop: Callable[..., Any] | None = None
        self._compiled: Callable[..., Any] | None = None
        functools.update_wrapper(self, function)

    def loop(self, function: Callable[..., Any]) -> Callable[..., Any]:
        """Decorator for the version numba compiles, on its first call."""
        self._loop = function
        return function

    def __call__(self, *args: Any) -> Any:
        if self._loop is None or active_backend() == "numpy":
            return self._numpy(*args)
        if self._compiled is None:
            self._compiled = _compile(self._loop)
        return self._compiled(*args)


kernel = Kernel
