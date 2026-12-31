"""Slow work in a process of its own, at low priority, so that a car that drives is left alone."""

from __future__ import annotations

import contextlib
import logging
import multiprocessing
import os
import signal
import sys
import threading
from collections.abc import Callable
from typing import Any

from pyssarv.record.info import RecordError

log = logging.getLogger(__name__)

_NICE = 10
_BELOW_NORMAL = 0x4000  # the same on Windows


class Worker:
    """Does one thing at a time. The process starts when it is needed first."""

    def __init__(self) -> None:
        self._turn = threading.Lock()
        self._process: Any = None
        self._pipe: Any = None
        self._cancelled = False

    @property
    def busy(self) -> bool:
        return self._turn.locked()

    def run(
        self,
        work: Callable[..., Any],
        *details: Any,
        progress: Callable[[float], None] | None = None,
    ) -> Any:
        """Do `work(*details)` over there, and wait for what it returns.

        Everything has to go through a pipe, and `work` has to be a function of a module. With
        `progress`, it gets a function as its last argument, to say what share is done.
        """
        with self._turn:
            self._cancelled = False
            try:
                self._start()
                self._pipe.send((work, details, progress is not None))
                while True:
                    kind, value = self._pipe.recv()
                    if kind == "progress":
                        progress(value)
                    elif kind == "failed":
                        raise RecordError(value)
                    else:
                        return value
            except (EOFError, OSError):
                self._drop()
                why = "it was cancelled" if self._cancelled else "its process ended early"
                raise RecordError(why) from None

    def cancel(self) -> None:
        """Give up what it does now."""
        self._cancelled = True
        if self._process is not None and self._turn.locked():
            self._process.terminate()

    def close(self) -> None:
        self.cancel()
        with self._turn:
            self._drop()

    def _start(self) -> None:
        if self._process is not None and self._process.is_alive():
            return
        self._drop()
        context = multiprocessing.get_context("spawn")
        self._pipe, theirs = context.Pipe()
        self._process = context.Process(
            target=_work, args=(theirs,), name="pyssarv-worker", daemon=True
        )
        self._process.start()
        theirs.close()

    def _drop(self) -> None:
        if self._process is not None:
            self._pipe.close()  # it ends when it notices
            self._process.join(1.0)
            if self._process.is_alive():
                self._process.terminate()
                self._process.join(1.0)
        self._process = self._pipe = None


def _work(pipe: Any) -> None:
    """The other process."""
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # Ctrl-C is for the one that started it
    _be_nice()
    with contextlib.suppress(EOFError, OSError):
        while True:
            work, details, tells = pipe.recv()
            extra = (lambda share: pipe.send(("progress", share)),) if tells else ()
            try:
                answer = "done", work(*details, *extra)
            except RecordError as error:
                answer = "failed", str(error)
            except Exception as error:
                log.exception("%s failed", work.__name__)
                answer = "failed", f"{type(error).__name__}: {error}"
            pipe.send(answer)


def _be_nice() -> None:
    with contextlib.suppress(OSError, AttributeError):
        if sys.platform == "win32":
            import ctypes

            kernel = ctypes.windll.kernel32
            kernel.GetCurrentProcess.restype = ctypes.c_void_p
            kernel.SetPriorityClass.argtypes = ctypes.c_void_p, ctypes.c_uint32
            kernel.SetPriorityClass(kernel.GetCurrentProcess(), _BELOW_NORMAL)
        else:
            os.nice(_NICE)
