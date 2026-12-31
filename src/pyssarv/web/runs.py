"""The link of the Runs page: it lists recordings, and sends what the page plays."""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import json
import logging
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from starlette.applications import Starlette
from starlette.responses import RedirectResponse
from starlette.routing import Route, WebSocketRoute
from starlette.websockets import WebSocket, WebSocketDisconnect

from pyssarv import __version__
from pyssarv.record.again import UNFINISHED
from pyssarv.record.info import RecordError
from pyssarv.record.library import Library, Run
from pyssarv.record.worker import Worker
from pyssarv.web.replay import open_run, read_choices, read_part, repeat_run, try_run
from pyssarv.web.serving import Door, NotAllowed, make_app
from pyssarv.web.wire import pack

log = logging.getLogger(__name__)

_LOOK_S = 2.0  # how often it looks for new files
_MOST_CALLS = 16  # that one page can have waiting


@dataclasses.dataclass(eq=False)
class _Reader:
    """One open Runs page."""

    socket: WebSocket
    role: str
    calls: set[asyncio.Task] = dataclasses.field(default_factory=set)
    sending: asyncio.Lock = dataclasses.field(default_factory=asyncio.Lock)
    changed: asyncio.Event = dataclasses.field(default_factory=asyncio.Event)

    async def send(self, message: dict[str, Any] | bytes) -> None:
        async with self.sending:
            await self.socket.send_bytes(message if isinstance(message, bytes) else pack(message))


class Runs:
    """Shows the recordings of a folder.

    Everyone who may come in can look at them. To name, delete, repeat or try one again takes the
    control key. `config` is the folder with saved settings.
    """

    def __init__(
        self,
        library: Library,
        door: Door,
        name: str,
        driving: bool = False,
        config: Path | None = None,
    ) -> None:
        self.library = library
        self.route = WebSocketRoute("/runs-link", self._link)
        self._door = door
        self._name = name
        self._driving = driving  # whether the page of a car is served beside it
        self._readers: list[_Reader] = []
        self._reading, self._repeating = Worker(), Worker()
        self._config = str(config) if config else None
        self._open = {
            "open": self._open_run,
            "part": self._read_part,
            "choices": self._read_choices,
        }
        self._changes: dict[str, Callable[..., Any]] = {
            "describe": library.describe,
            "delete": library.delete,
        }

    @property
    def app(self) -> Starlette:
        """Only this page, without a car."""
        return make_app([self.route, Route("/", lambda request: RedirectResponse("runs.html"))])

    def close(self) -> None:
        self._reading.close()
        self._repeating.close()

    async def _link(self, socket: WebSocket) -> None:
        found = await self._door.open(socket)
        if found is None:
            return
        reader = _Reader(socket, found[0])
        self._readers.append(reader)
        try:
            await reader.send(
                {
                    "type": "setup",
                    "role": reader.role,
                    "name": self._name,
                    "version": __version__,
                    "shared": self._door.access.keys is not None,
                    "driving": self._driving,
                    "folder": str(self.library.folder),
                }
            )
            async with asyncio.TaskGroup() as tasks:
                tasks.create_task(self._send_list(reader))
                tasks.create_task(self._listen(reader, tasks))
        except* (WebSocketDisconnect, RuntimeError) as gone:  # the page was closed or reloaded
            log.debug("a visitor left: %s", gone.exceptions)
        finally:
            self._readers.remove(reader)

    async def _send_list(self, reader: _Reader) -> None:
        """The runs at first, and again after each change in the folder."""
        sent = None
        while True:
            runs = [_describe(run) for run in await asyncio.to_thread(self.library.runs)]
            if runs != sent:
                await reader.send({"type": "runs", "runs": runs})
                sent = runs
            reader.changed.clear()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(reader.changed.wait(), _LOOK_S)

    async def _listen(self, reader: _Reader, tasks: asyncio.TaskGroup) -> None:
        while True:
            text = await reader.socket.receive_text()
            try:
                message = json.loads(text)
                if message["type"] == "ping":
                    await reader.send({"type": "pong", "sent": float(message["sent"])})
                elif message["type"] == "call":
                    if len(reader.calls) >= _MOST_CALLS:
                        raise ValueError("too many calls at once")
                    task = tasks.create_task(self._answer(reader, message))
                    reader.calls.add(task)
                    task.add_done_callback(reader.calls.discard)
            except (KeyError, TypeError, ValueError, AttributeError) as error:
                log.warning("ignored a message from the Runs page: %r", error)

    async def _answer(self, reader: _Reader, message: dict[str, Any]) -> None:
        reply: dict[str, Any] = {"type": "reply", "id": message.get("id")}
        try:
            details = message.get("with") or {}
            reply["result"] = await self._do(reader, str(message.get("do")), details)
        except (RecordError, NotAllowed) as error:
            reply["error"] = str(error)
        except Exception as error:
            log.exception("'%s' failed", message.get("do"))
            reply["error"] = f"{type(error).__name__}: {error}"
        if isinstance(reply.get("result"), bytes):  # it was packed by the other process
            data = reply.pop("result")
            async with reader.sending:
                await reader.socket.send_bytes(pack({**reply, "follows": True}))
                await reader.socket.send_bytes(data)
        else:
            await reader.send(reply)

    async def _do(self, reader: _Reader, action: str, details: dict[str, Any]) -> Any:
        if action in self._open:
            return await self._open[action](**details)
        if reader.role != "control":
            raise NotAllowed("this key only allows watching")
        if action == "repeat":
            return await self._repeat(reader, **details)
        if action == "try_again":
            return await self._try_again(reader, **details)
        if action == "cancel_repeat":
            return self._repeating.cancel()
        if action not in self._changes:
            raise RecordError(f"unknown action '{action}'")
        await asyncio.to_thread(self._changes[action], **details)
        self._tell_everyone()
        return None

    def _tell_everyone(self) -> None:
        for one in self._readers:
            one.changed.set()

    async def _open_run(self, file: str) -> bytes:
        path = self.library.path(str(file))
        return await asyncio.to_thread(self._reading.run, open_run, str(path))

    async def _read_part(self, file: str, number: int) -> bytes:
        path = self.library.path(str(file))
        return await asyncio.to_thread(self._reading.run, read_part, str(path), max(0, int(number)))

    async def _read_choices(self, file: str) -> dict[str, Any]:
        path = self.library.path(str(file))
        return await asyncio.to_thread(self._reading.run, read_choices, str(path), self._config)

    async def _repeat(self, reader: _Reader, file: str) -> dict[str, Any]:
        return await self._work(reader, file, repeat_run)

    async def _try_again(
        self,
        reader: _Reader,
        file: str,
        at: float,
        others: dict[str, dict[str, Any]],
        alone: bool = False,
        seconds: float | None = None,
        laps: int = 0,
        name: str = "",
    ) -> dict[str, Any]:
        unfinished = self.library.folder / f"{uuid.uuid4().hex}{UNFINISHED}"
        seconds = None if seconds is None else float(seconds)
        details = float(at), others, bool(alone), seconds, int(laps), str(name), str(unfinished)
        try:
            return await self._work(reader, file, try_run, *details)
        finally:
            with contextlib.suppress(OSError):
                unfinished.unlink(missing_ok=True)  # it is there if this was cancelled
            self._tell_everyone()

    async def _work(
        self, reader: _Reader, file: str, what: Callable[..., Any], *details: Any
    ) -> dict[str, Any]:
        """Do something that takes a while, and tell this page how far it is."""
        path = self.library.path(str(file))
        if self._repeating.busy:
            raise RecordError("another run is being repeated or tried again")
        loop = asyncio.get_running_loop()

        def progress(share: float) -> None:
            message = {"type": "progress", "file": file, "share": share}
            asyncio.run_coroutine_threadsafe(_try_to_send(reader, message), loop)

        run = self._repeating.run
        try:
            return await asyncio.to_thread(run, what, str(path), *details, progress=progress)
        except asyncio.CancelledError:  # the page was closed
            self._repeating.cancel()
            raise


async def _try_to_send(reader: _Reader, message: dict[str, Any]) -> None:
    with contextlib.suppress(WebSocketDisconnect, RuntimeError):
        await reader.send(message)


def _describe(run: Run) -> dict[str, Any]:
    return {
        "file": run.file,
        "size": run.size,
        "growing": run.growing,
        "problem": run.problem,
        "seconds": run.info.end - run.info.start,
        **dataclasses.asdict(run.info),
    }
