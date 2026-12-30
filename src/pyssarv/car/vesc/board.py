"""Finding a VESC and talking to it."""

from __future__ import annotations

import time
from collections.abc import Iterable

import serialx

from pyssarv.car.link import Link, LinkError
from pyssarv.car.vesc import protocol, settings

# What a VESC calls itself on USB. Other boards with the same chip can use it too.
USB_ID = (0x0483, 0x5740)
REPLY_S = 0.05
SETTINGS_S = 0.5  # they are long, and slow on the UART pins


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
    """An open connection to a VESC."""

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
        for block in (protocol.MOTOR_SETTINGS, protocol.APP_SETTINGS):
            answer = self.ask(block, within=SETTINGS_S)
            if answer:
                found |= settings.read(answer[block]) or {}
        return found

    def close(self) -> None:
        self._link.close()

    def _first_reply(self) -> bytes:
        for _ in range(5):  # the first can be lost while the port settles
            answer = self.ask(protocol.FIRMWARE)
            if answer:
                return answer[protocol.FIRMWARE]
        raise LinkError("silent", f"nothing answers on {self._link.address}")
