"""The disparity extender: the farthest place that the car can reach in a straight line."""

from __future__ import annotations

import math

import numpy as np

from pyssarv.core import param
from pyssarv.driver import DRIVER, View
from pyssarv.driver._direction import DirectionDriver, ahead, ends, fan, farthest_beam, target
from pyssarv.messages import Shape


@DRIVER.register("disparity_extender")
class DisparityExtender(DirectionDriver):
    """Steers to the farthest place, after making every edge as wide as the car needs.

    Where the distance jumps from one beam to the next, there is an edge. The car is wider than a
    beam, so the beams beside the edge do not count as longer than the edge is far away.
    """

    class Params(DirectionDriver.Params):
        margin: float = param(
            0.2, min=0.0, max=1.0, step=0.05, unit="m",
            help="Room to keep between the car's side and an edge.",
        )  # fmt: skip
        jump: float = param(
            0.2, min=0.05, max=2.0, step=0.05, unit="m",
            help="How much two neighboring beams must differ to be an edge.",
        )  # fmt: skip
        farthest: float = param(
            10.0, min=1.0, max=30.0, step=1.0, unit="m", shared=True,
            help="Whatever is farther away counts as this far.",
        )  # fmt: skip

    def direction(self, now: View) -> tuple[float, list[Shape]]:
        p, car = self.params, now.car
        angles, ranges = ahead(now.scan, p.view, p.farthest)
        edges = np.flatnonzero(np.abs(np.diff(ranges)) > p.jump)
        reach = extended(ranges, edges, car.width / 2 + p.margin, now.scan.step)
        beam = farthest_beam(reach)
        nearer = edges + (ranges[edges + 1] < ranges[edges])
        return float(angles[beam]), [
            fan(car, angles, reach),
            Shape("dots", ends(car, angles[nearer], ranges[nearer]), "danger", 6.0),
            *target(car, float(angles[beam]), float(reach[beam])),
        ]


def extended(ranges: np.ndarray, edges: np.ndarray, half: float, step: float) -> np.ndarray:
    """How far the car gets along each beam, if it needs `half` meters on both sides of an edge.

    An edge lies between a beam and the next one.
    """
    reach = ranges.copy()
    for beam in edges:
        near = float(min(ranges[beam], ranges[beam + 1]))
        beams = math.ceil(math.asin(min(1.0, half / max(near, 1e-3))) / step)
        if ranges[beam] < ranges[beam + 1]:
            beside = slice(beam + 1, beam + 1 + beams)
        else:
            beside = slice(max(beam + 1 - beams, 0), beam + 1)
        reach[beside] = np.minimum(reach[beside], near)
    return reach
