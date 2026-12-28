"""Following a wall with two beams and a PID controller."""

from __future__ import annotations

import math
from typing import Any, Literal

import numpy as np

from pyssarv.core import param
from pyssarv.driver import DRIVER, View
from pyssarv.driver.follow_wall import FollowWall, Room
from pyssarv.messages import Scan, Shape

_BEAM = math.radians(2)  # each of the two is the middle value of this many beams on both sides
_MOST_SUM = 0.3  # m s


@DRIVER.register("follow_wall_pid")
class FollowWallPid(FollowWall):
    """The classic way to follow a wall: two beams measure it, and a PID controller steers.

    Simple, and good to learn from. `follow_wall` sees corners earlier and is steadier.
    """

    class Params(FollowWall.Params):
        side: Literal["left", "right", "middle"] = param(
            "left", shared=True, help="Which wall it follows."
        )
        beams: float = param(
            50.0, min=20.0, max=80.0, step=5.0, unit="deg",
            help="Angle between the beam to the side and the one ahead of it.",
        )  # fmt: skip
        ki: float = param(
            0.0, min=0.0, max=5.0, step=0.1, unit="rad/(m s)",
            help="Adds steering for as long as it stays off.",
        )  # fmt: skip
        kd: float = param(
            0.0, min=0.0, max=1.0, step=0.01, unit="rad s/m",
            help="Adds steering against getting farther off. Makes the wheels shake.",
        )  # fmt: skip

    def __init__(self, params: Any = None) -> None:
        super().__init__(params)
        self.forget()

    def forget(self) -> None:
        super().forget()
        self._sum = 0.0
        self._before: float | None = None

    def look(self, now: View, reach: float) -> tuple[Room, Room, float, list[Shape]]:
        between, half = math.radians(self.params.beams), now.car.width / 2
        lidar = np.array([now.car.lidar_forward, 0.0])
        rooms, shapes = [], []
        for name, way in (("left", 1), ("right", -1)):
            beside = _beam(now.scan, way * math.pi / 2)
            ahead = _beam(now.scan, way * (math.pi / 2 - between))
            # The angle at which the car heads away from the wall.
            away = math.atan2(ahead * math.cos(between) - beside, ahead * math.sin(between))
            distance = beside * math.cos(away) - half
            rooms.append(Room(distance, distance + reach * math.sin(away)))
            if self.params.side in (name, "middle"):
                for range_, angle in ((beside, math.pi / 2), (ahead, math.pi / 2 - between)):
                    end = range_ * np.array([math.cos(angle), way * math.sin(angle)])
                    shapes.append(Shape("line", np.stack([lidar, lidar + end]), "start"))
        return *rooms, 0.0, shapes

    def steer(self, off: float, elapsed: float) -> float:
        p = self.params
        change = (off - self._before) / elapsed if self._before is not None and elapsed else 0.0
        self._before = off
        self._sum = max(-_MOST_SUM, min(_MOST_SUM, self._sum + off * elapsed))
        return p.kp * off + p.ki * self._sum + p.kd * change


def _beam(scan: Scan, angle: float) -> float:
    """How far it is in one direction. The middle value of a few beams, so with less noise."""
    middle = (angle - scan.first_angle) / scan.step
    width = _BEAM / scan.step
    first, last = math.ceil(middle - width), math.floor(middle + width)
    near = scan.ranges[max(first, 0) : max(last + 1, 0)]
    return float(np.median(near)) if len(near) else scan.max_range
