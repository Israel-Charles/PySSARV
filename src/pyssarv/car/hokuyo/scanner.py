"""An open connection to a Hokuyo LiDAR."""

from __future__ import annotations

import contextlib
import time

import numpy as np

from pyssarv.car.hokuyo import scip
from pyssarv.car.link import Link, LinkError

PORT = 10940
_SILENT_S = 1.0


class Scanner:
    """Asks what the LiDAR is, then takes every scan it sends.

    Each question is asked when the one before is answered, so `poll` never has to wait.
    """

    def __init__(self, address: str) -> None:
        self.address = address.removeprefix("tcp://")
        if ":" not in self.address:
            self.address += f":{PORT}"
        self._link = Link(f"tcp://{self.address}")
        self._replies = scip.Replies()
        self._heard_at = time.monotonic()
        self.shape: scip.Shape | None = None
        self.about = ""
        self.clock = 0  # the LiDAR's own, in milliseconds
        self.damaged = 0  # scans
        self._ask(scip.STOP)  # it may still be sending scans to a program that is gone

    def poll(self, wait: float = 0.0) -> np.ndarray | None:
        """The distances of the newest scan that has arrived, in millimeters."""
        newest = None
        try:
            for reply in self._replies.feed(self._link.read(wait)):
                self._heard_at = time.monotonic()
                newest = self._take(reply, newest)
        except scip.ScipError as error:
            raise LinkError("wrong", str(error)) from error
        if time.monotonic() - self._heard_at > _SILENT_S:
            raise LinkError("silent", f"the LiDAR at {self.address} says nothing")
        return newest

    def close(self) -> None:
        with contextlib.suppress(LinkError):
            self._ask(scip.STOP)
        self._link.close()

    def _take(self, reply: scip.Reply, newest: np.ndarray | None) -> np.ndarray | None:
        what = reply.request[:2]
        if what == scip.SCANS and reply.status == scip.SCAN and self.shape:
            try:
                self.clock, distances = scip.measured(reply)
                if distances.size == self.shape.beams:
                    return distances
            except scip.ScipError:
                pass
            self.damaged += 1
            return newest
        if reply.status != scip.OK and what != scip.STOP:
            raise LinkError("wrong", f"the LiDAR refused {what} with status {reply.status}")
        if what == scip.STOP:
            self._ask(scip.VERSION)
        elif what == scip.VERSION:
            about = scip.fields(reply)
            names = (about.get("PROD", ""), about.get("FIRM", ""), about.get("SERI", ""))
            self.about = "{}, firmware {}, serial number {}".format(*names)
            self._ask(scip.SHAPE)
        elif what == scip.SHAPE:
            self.shape = scip.shape(reply)
            self._ask(scip.scans(self.shape))
        return newest

    def _ask(self, what: str) -> None:
        self._link.write(scip.request(what))
