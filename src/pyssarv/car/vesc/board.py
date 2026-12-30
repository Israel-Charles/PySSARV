"""Finding a VESC and talking to it."""

from __future__ import annotations

import math
import time
from collections.abc import Iterable

import serialx

from pyssarv.car.link import Link, LinkError
from pyssarv.car.vesc import protocol, settings

# What a VESC calls itself on USB. Other boards with the same chip can use it too.
USB_ID = (0x0483, 0x5740)
REPLY_S = 0.05
SETTINGS_S = 0.5  # they are long, and slow on the UART pins
STORING_S = 10.0  # at most, usually 0.3
_RESTARTS_S = 5.0  # at most until it goes away, usually 0.2
_ASK_AGAIN_S = 1.0
_GONE = 3  # questions without an answer


def ports() -> list[str]:
    """The serial ports that could be a VESC."""
    return [one.device for one in serialx.list_serial_ports() if (one.vid, one.pid) == USB_ID]


def find(port: str = "auto") -> str:
    """The port to use: the one given, or the only one that could be a VESC."""
    if port != "auto":
        return port
    found = ports()
    if not found:
        raise LinkError("missing", "no VESC on any USB port")
    if len(found) > 1:
        raise LinkError("wrong", f"more than one could be the VESC: {', '.join(found)}")
    return found[0]


class Board:
    """An open connection to a VESC.

    What is sent just before closing can get lost. If it matters, ask something with it.
    """

    def __init__(self, address: str) -> None:
        self._link = Link(address)
        self._packets = protocol.Packets()
        try:
            self.firmware = protocol.firmware(self._first_reply())
            if self.firmware.version < protocol.OLDEST:
                raise LinkError("wrong", f"{self.firmware} is too old, 5.03 is the oldest")
        except protocol.ProtocolError as error:
            self.close()
            raise LinkError("wrong", f"what answers on {address} is not a VESC") from error
        except LinkError:
            self.close()
            raise

    def send(self, *messages: bytes) -> None:
        self._link.write(b"".join(map(protocol.packet, messages)))

    def ask(
        self, *what: int, orders: Iterable[bytes] = (), within: float = REPLY_S
    ) -> dict[int, bytes]:
        """Send orders and questions together. Returns the answers that came, by question."""
        self.send(*orders, *map(protocol.ask, what))
        return self._answers(what, within)

    def _answers(self, what: tuple[int, ...], within: float) -> dict[int, bytes]:
        answers: dict[int, bytes] = {}
        until = time.monotonic() + within
        while len(answers) < len(what) and (left := until - time.monotonic()) > 0:
            for message in self._packets.feed(self._link.read(left)):
                if message[0] in what:
                    answers[message[0]] = message
        if len(answers) < len(what):
            self._packets.clear()
        return answers

    def settings(self) -> dict[str, float]:
        """The stored settings that matter to a car. Those that cannot be read are left out."""
        found: dict[str, float] = {}
        for kind in settings.BLOCKS:
            block = self._block(kind)
            if block and settings.known(block):
                found |= settings.read(block)
        return found

    def blocks(self) -> dict[int, bytes]:
        """All its settings, as it sends them."""
        found = {}
        for kind, name in settings.BLOCKS.items():
            block = self._block(kind) or self._block(kind)
            if not block:
                raise LinkError("silent", f"the VESC does not tell its {name} settings")
            found[kind] = block
        return found

    def store(self, block: bytes) -> None:
        """Have it use these settings, and keep them for good. It lets go of the motor for that."""
        number = protocol.STORE[block[0]]
        self.send(bytes((number,)) + block[1:])
        if not self._answers((number,), STORING_S):
            raise LinkError("silent", "the VESC did not say that it took the settings")

    def restart(self) -> None:
        """Start the VESC again, and close the connection. A port on USB goes away meanwhile."""
        until, asked, silent = time.monotonic() + _RESTARTS_S, -math.inf, 0
        try:
            while silent < _GONE:
                now = time.monotonic()
                if now > until:
                    raise LinkError("wrong", "it does not restart")
                if not silent and now - asked > _ASK_AGAIN_S:
                    self.send(bytes((protocol.RESTART,)))
                    asked = now
                silent = 0 if self.ask(protocol.VALUES) else silent + 1
        except LinkError as error:
            if error.reason != "lost":
                raise
        finally:
            self.close()

    def _block(self, kind: int) -> bytes | None:
        return self.ask(kind, within=SETTINGS_S).get(kind)

    def close(self) -> None:
        self._link.close()

    def _first_reply(self) -> bytes:
        for _ in range(5):  # the first can be lost while the port settles
            answer = self.ask(protocol.FIRMWARE)
            if answer:
                return answer[protocol.FIRMWARE]
        raise LinkError("silent", f"nothing answers on {self._link.address}")
