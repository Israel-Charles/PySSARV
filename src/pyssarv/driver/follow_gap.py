"""Following the widest gap."""

from __future__ import annotations

import math
from typing import Literal

import numpy as np

from pyssarv.core import param
from pyssarv.driver import DRIVER, View
from pyssarv.driver._direction import (
    DirectionDriver,
    ahead,
    ends,
    fan,
    farthest_beam,
    runs,
    target,
)
from pyssarv.messages import Shape

_AS_WIDE = 0.8  # a gap with this share of the widest one counts as just as wide


@DRIVER.register("follow_gap")
class FollowGap(DirectionDriver):
    """Steers into the widest gap between the things it sees.

    It draws a bubble around the nearest hit and leaves out all beams through it. The longest
    run of beams that are left and reach far is the gap. Of two that are about as wide, it takes
    the one closer to straight ahead, so that it stays with its choice once it turns.
    """

    class Params(DirectionDriver.Params):
        aim: Literal["middle", "farthest"] = param(
            "middle", help="Which part of the gap it steers to: its middle, or its deepest beam."
        )
        bubble: float = param(
            0.3, min=0.0, max=1.5, step=0.05, unit="m",
            help="Radius of the bubble around the nearest hit.",
        )  # fmt: skip
        depth: int = param(
            30, min=0, max=95, step=5, unit="%",
            help="A gap is made of beams that reach at least this share of the farthest one.",
        )  # fmt: skip
        farthest: float = param(
            10.0, min=1.0, max=30.0, step=1.0, unit="m", shared=True,
            help="Whatever is farther away counts as this far.",
        )  # fmt: skip

    def direction(self, now: View) -> tuple[float, list[Shape]]:
        p, car = self.params, now.car
        angles, ranges = ahead(now.scan, p.view, p.farthest)
        nearest = int(ranges.argmin())
        half = math.asin(min(1.0, p.bubble / max(float(ranges[nearest]), 1e-3)))
        outside = np.abs(angles - angles[nearest]) > half
        first, end = widest(angles, outside & (ranges >= p.depth / 100 * ranges.max()))
        if first == end:  # the bubble covers everything
            beam = farthest_beam(ranges)
        elif p.aim == "middle":
            beam = (first + end - 1) // 2
        else:
            beam = first + farthest_beam(ranges[first:end])
        around = np.linspace(0.0, math.tau, 25)
        bubble = ends(car, angles[[nearest]], ranges[[nearest]]) + p.bubble * np.stack(
            [np.cos(around), np.sin(around)], axis=1
        )
        return float(angles[beam]), [
            fan(car, angles[first:end], ranges[first:end]),
            Shape("area", bubble, "blocked"),
            *target(car, float(angles[beam]), float(ranges[beam])),
        ]


def widest(angles: np.ndarray, chosen: np.ndarray) -> tuple[int, int]:
    """The widest run of chosen beams, or the one closest to straight ahead of those as wide."""
    found = runs(chosen)
    if not len(found):
        return 0, 0
    count = found[:, 1] - found[:, 0]
    found = found[count >= _AS_WIDE * count.max()]
    right, left = angles[found[:, 0]], angles[found[:, 1] - 1]
    first, end = found[np.maximum(np.maximum(right, -left), 0.0).argmin()]
    return int(first), int(end)
