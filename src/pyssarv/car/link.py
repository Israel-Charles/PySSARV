"""Bytes to and from a device, through a serial port or over the network."""

from __future__ import annotations

import contextlib
import errno
import socket
import sys
from typing import Literal

import serialx

_BAUD = 115200  # a serial port over USB ignores it
_CHUNK = 65536
Reason = Literal["missing", "denied", "busy", "silent", "lost", "wrong"]


class LinkError(Exception):
    """A device cannot be used. `reason` tells what kind of problem it is."""

    def __init__(self, reason: Reason, message: str) -> None:
        super().__init__(message)
        self.reason = reason


class Link:
    """An open connection to `address`, such as `/dev/ttyACM0`, `COM3` or `tcp://host:port`."""

    def __init__(self, address: str, wait: float = 0.5) -> None:
        self.address = address
        self._socket: socket.socket | None = None
        self._port: serialx.BaseSerial | None = None
        try:
            if address.startswith("tcp://"):
                self._socket = socket.create_connection(host_and_port(address), wait)
                self._socket.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            else:
                self._port = serialx.serial_for_url(
                    address, _BAUD, read_timeout=0.0, write_timeout=wait, exclusive=True
                )
                self._port.open()
        except (OSError, serialx.SerialException) as error:
            self.close()
            raise _explained(error, address) from error

    def write(self, data: bytes) -> None:
        try:
            if self._socket:
                self._socket.settimeout(0.5)
                self._socket.sendall(data)
            elif self._port:
                self._port.write(data)
        except (OSError, serialx.SerialException) as error:
            raise LinkError("lost", f"the connection to {self.address} was lost") from error

    def read(self, wait: float = 0.0) -> bytes:
        """What has arrived, or nothing if nothing does within `wait` seconds."""
        try:
            if self._socket:
                self._socket.settimeout(wait)
                data = self._socket.recv(_CHUNK)
                if not data:
                    raise ConnectionResetError("closed by the other side")
                return data
            if self._port:
                buffer = bytearray(4096)
                return bytes(buffer[: self._port.readinto(buffer, timeout=wait)])
        except (TimeoutError, BlockingIOError):
            return b""
        except (OSError, serialx.SerialException) as error:
            raise LinkError("lost", f"the connection to {self.address} was lost") from error
        return b""

    def close(self) -> None:
        for one in (self._socket, self._port):
            if one is not None:
                with contextlib.suppress(OSError, serialx.SerialException):
                    one.close()


def host_and_port(address: str) -> tuple[str, int]:
    """The parts of `tcp://host:port`, with or without what is before the host."""
    host, _, port = address.removeprefix("tcp://").rpartition(":")
    if not host or not port.isdecimal() or not 0 < int(port) < 65536:
        raise LinkError("wrong", f"'{address}' is not an address like 192.168.0.10:10940")
    return host, int(port)


def _explained(error: Exception, address: str) -> LinkError:
    number = getattr(error, "errno", None)
    if address.startswith("tcp://"):
        if isinstance(error, ConnectionRefusedError):
            return LinkError("missing", f"{address} is there, but nothing answers on that port")
        return LinkError("silent", f"no answer from {address}")
    # Windows calls a port that another program has open "access denied".
    if number == errno.EBUSY or (sys.platform == "win32" and isinstance(error, PermissionError)):
        return LinkError("busy", f"another program is using {address}")
    if isinstance(error, PermissionError):
        return LinkError("denied", f"no permission to use {address}")
    if isinstance(error, FileNotFoundError):
        return LinkError("missing", f"there is no port {address}")
    return LinkError("lost", f"{address} cannot be opened ({error})")
