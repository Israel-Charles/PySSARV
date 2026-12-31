"""A Hokuyo LiDAR, such as the UST-10LX."""

from __future__ import annotations

import math
from typing import Any, ClassVar

import numpy as np

from pyssarv.car.hokuyo.scanner import Scanner
from pyssarv.car.hokuyo.scip import NEAREST_MM, NOTHING_MM
from pyssarv.car.hokuyo.scip import Shape as Beams
from pyssarv.car.link import LinkError
from pyssarv.car_specs import CarSpecs
from pyssarv.core import Inputs, Module, ModuleParams, param
from pyssarv.messages import Device, Drawing, Scale, Scan, Shape

_RETRY_S = 1.0
_RED_M = 0.3  # hits closer than this all look the same


class Hokuyo(Module):
    """Measures the distance to everything around, with a Hokuyo LiDAR on the network.

    It writes no scan while the LiDAR is gone, covered or blind, so whoever needs one stops.
    """

    inputs: ClassVar = {"car_specs": CarSpecs}
    outputs: ClassVar = {"scan": Scan, "draw_lidar": Drawing, "hokuyo": Device}
    outside = True

    class Params(ModuleParams):
        rate_hz: float = param(
            200.0, min=0.1, max=1000.0, unit="Hz", help="How often it looks for a new scan."
        )
        address: str = param("192.168.0.10", help="The LiDAR's address on the network.")
        upside_down: bool = param(False, help="The LiDAR is mounted with its top down.")
        max_range: float = param(
            30.0, min=1.0, max=30.0, step=1.0, unit="m", help="Hits farther away are left out."
        )
        fewest_hits: int = param(
            10, min=0, max=100, step=5, unit="%",
            help="With a smaller share of its beams hitting something, a scan is not used.",
        )  # fmt: skip
        most_covered: int = param(
            20, min=0, max=100, step=5, unit="%",
            help="With a larger share of its beams ending right at the LiDAR, a scan is not used.",
        )  # fmt: skip
        color_far: float = param(
            10.0, min=1.0, max=100.0, step=1.0, unit="m", help="Where the colors of the hits end."
        )

    def __init__(self, params: Any = None) -> None:
        super().__init__(params)
        self._scanner: Scanner | None = None
        self._retry_at = -math.inf

    def params_changed(self, old: Any) -> None:
        if self.params.address != old.address:
            self.close()

    def step(self, inputs: Inputs, now: float) -> dict[str, Any] | None:
        try:
            if self._scanner is None:
                if now < self._retry_at:
                    return None
                self._scanner = Scanner(self.params.address)
            distances = self._scanner.poll()
        except LinkError as error:
            self.close()
            self._retry_at = now + _RETRY_S
            return {"hokuyo": Device(False, problem=str(error)), "draw_lidar": Drawing()}
        if distances is None:
            return None
        return self.look_at(distances, self._scanner, inputs["car_specs"] or CarSpecs())

    def look_at(self, distances: np.ndarray, scanner: Scanner, car: CarSpecs) -> dict[str, Any]:
        """What to tell the others about a scan."""
        problem = self._blind(distances)
        if problem:
            return {"hokuyo": Device(False, scanner.about, problem), "draw_lidar": Drawing()}
        scan = self._scan(distances, scanner.shape)
        return {
            "scan": scan,
            "draw_lidar": self._draw(scan, car),
            "hokuyo": Device(True, scanner.about),
        }

    def close(self) -> None:
        if self._scanner:
            self._scanner.close()
        self._scanner = None
        self._retry_at = -math.inf

    def _blind(self, distances: np.ndarray) -> str:
        """Why this scan cannot be trusted, if so."""
        covered = round(100 * float(np.mean(distances < NEAREST_MM)))
        hits = round(100 * float(np.mean((distances >= NEAREST_MM) & (distances <= NOTHING_MM))))
        if covered > self.params.most_covered:
            return f"covered: {covered}% of its beams end right at the LiDAR"
        if hits < self.params.fewest_hits:
            return f"blind: only {hits}% of its beams hit something"
        return ""

    def _scan(self, distances: np.ndarray, shape: Beams) -> Scan:
        farthest = self.params.max_range
        ranges = distances / 1000.0
        ranges[(distances < NEAREST_MM) | (ranges > farthest)] = farthest
        first = shape.first_angle
        if self.params.upside_down:
            ranges, first = ranges[::-1].copy(), -(first + (shape.beams - 1) * shape.step)
        ranges.setflags(write=False)
        return Scan(ranges, first, shape.step, farthest)

    def _draw(self, scan: Scan, car: CarSpecs) -> Drawing:
        hit = scan.ranges < scan.max_range
        angles, ranges = scan.angles[hit], scan.ranges[hit]
        dots = np.stack([np.cos(angles), np.sin(angles)], axis=1) * ranges[:, None]
        colors = Scale("LiDAR distance", ranges, _RED_M, self.params.color_far, "m", log=True)
        shape = Shape("dots", dots + np.array([car.lidar_forward, 0.0]), colors, 4.0)
        return Drawing((shape,), from_car=True)
