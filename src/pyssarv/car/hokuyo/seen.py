"""The few numbers that tell whether a LiDAR sees what a person sees."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from pyssarv.messages import Scan

_BESIDE = math.radians(2)  # beams this close to a direction count as pointing there


@dataclass(frozen=True)
class Seen:
    """Distances in meters from the LiDAR, or `None` where nothing is."""

    ahead: float | None
    left: float | None
    right: float | None
    nearest: float
    nearest_at: float  # degrees, positive to the left
    hits: float  # share of the beams that hit something

    @classmethod
    def of(cls, scan: Scan) -> Seen:
        angles, hit = scan.angles, scan.ranges < scan.max_range

        def toward(angle: float) -> float | None:
            ranges = scan.ranges[hit & (np.abs(angles - angle) < _BESIDE)]
            return float(np.median(ranges)) if ranges.size else None

        nearest = int(np.argmin(scan.ranges))
        return cls(
            ahead=toward(0.0),
            left=toward(math.pi / 2),
            right=toward(-math.pi / 2),
            nearest=float(scan.ranges[nearest]),
            nearest_at=math.degrees(angles[nearest]),
            hits=float(hit.mean()),
        )
