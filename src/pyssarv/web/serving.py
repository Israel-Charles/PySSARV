"""What the pages have in common: who may come in, and how their files are served."""

from __future__ import annotations

import asyncio
import json
import logging
import mimetypes
import socket
import weakref
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import uvicorn
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.routing import BaseRoute, Mount
from starlette.staticfiles import StaticFiles
from starlette.websockets import WebSocket

from pyssarv.web.access import Access, Role

log = logging.getLogger(__name__)

# Windows takes these from the registry, where they can be wrong, and browsers then refuse them.
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("image/svg+xml", ".svg")

_HELLO_S = 10.0
_LARGEST_MESSAGE = 64 * 1024
_REFUSED = 4401  # WebSocket close code for a wrong key
_WRONG_KEY_S = 1.0  # what a wrong key costs, so that keys cannot be guessed quickly


class NotAllowed(Exception):
    """The visitor may not do that."""


class Door:
    """Lets visitors in, one key at a time per address. All pages of a car share it."""

    def __init__(self, access: Access) -> None:
        self.access = access
        self._checks: weakref.WeakValueDictionary[str, asyncio.Lock] = weakref.WeakValueDictionary()

    async def open(self, socket: WebSocket) -> tuple[Role, str] | None:
        """What a visitor may do, and the name of their page. Or None, and they are gone."""
        headers = socket.headers
        if not self.access.allows(headers.get("host", ""), headers.get("origin")):
            await socket.close(1008)
            return None
        await socket.accept()
        try:
            hello = json.loads(await asyncio.wait_for(socket.receive_text(), _HELLO_S))
            key, name = str(hello.get("key") or ""), str(hello.get("name") or "")[:40]
        except (TimeoutError, KeyError, ValueError, AttributeError):
            await socket.close(1008)
            return None
        role = await self._check(key, socket.client.host if socket.client else "")
        if role is None:
            log.warning("a visitor with a wrong key was refused")
            await socket.close(_REFUSED)
            return None
        return role, name

    async def _check(self, key: str, address: str) -> Role | None:
        """The next key waits after a wrong one."""
        turn = self._checks.setdefault(address, asyncio.Lock())
        async with turn:
            role = self.access.role(key)
            if role is None and key:
                await asyncio.sleep(_WRONG_KEY_S)
            return role


def make_app(links: Sequence[BaseRoute]) -> Starlette:
    """The files of the pages, and the links that they use."""
    files = StaticFiles(directory=Path(__file__).parent / "static", html=True)
    return Starlette(routes=[*links, Mount("/", files)], middleware=[Middleware(_Headers)])


class _Headers:
    """Tells the browser to load nothing from elsewhere, and to notice a new version."""

    _ADDED = (
        (b"content-security-policy", b"default-src 'self'; img-src 'self' data:; "
         b"base-uri 'none'; form-action 'none'; frame-ancestors 'none'"),
        (b"cache-control", b"no-cache"),
        (b"x-content-type-options", b"nosniff"),
    )  # fmt: skip

    def __init__(self, app: Any) -> None:
        self._app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        async def with_headers(message: Any) -> None:
            if message["type"] == "http.response.start":
                message["headers"] = [*message["headers"], *self._ADDED]
            await send(message)

        await self._app(scope, receive, with_headers)


def listen(host: str, port: int) -> socket.socket:
    """Open the port. Visitors who come before the server runs wait for it."""
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):  # Windows would share the port otherwise
            server.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind((host, port))
        server.listen()
    except OSError:
        server.close()
        raise
    return server


def make_server(app: Starlette) -> uvicorn.Server:
    """A server to `run` with the socket from `listen`."""
    return uvicorn.Server(
        uvicorn.Config(
            app,
            log_level="warning",
            ws_max_size=_LARGEST_MESSAGE,
            timeout_graceful_shutdown=1,
            lifespan="off",
        )
    )
