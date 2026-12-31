"""A simulated LiDAR."""

from __future__ import annotations

import math
from typing import Any, ClassVar

import numpy as np

from pyssarv.car_specs import CarSpecs
from pyssarv.core import Inputs, Module, ModuleParams, param, rate
from pyssarv.maps import Track
from pyssarv.messages import CarState, Drawing, Pose, Scale, Scan, Shape
from pyssarv.sim.raycast import cast, cast_cells

_RED_M = 0.3  # hits closer than this all look the same


class Lidar(Module):
    """Measures the distance to the walls all around. The defaults match a Hokuyo UTM-30LX.

    Like a real one, it reports whole millimeters.
    """

    inputs: ClassVar = {"car_specs": CarSpecs, "true_state": CarState, "track": Track}
    outputs: ClassVar = {"scan": Scan, "draw_lidar": Drawing}

    class Params(ModuleParams):
        rate_hz: float = rate(40.0)
        beams: int = param(1081, min=9, max=4001, help="Measurements per turn.")
        field_of_view: float = param(
            270.0, min=10.0, max=360.0, step=5.0, unit="deg", help="Centered on straight ahead."
        )
        max_range: float = param(30.0, min=1.0, max=100.0, step=1.0, unit="m", help="Farthest.")
        noise: float = param(
            0.01, min=0.0, max=0.5, step=0.005, unit="m", help="Spread of the measured distance."
        )
        seed: int = param(0, min=0, max=2**31 - 1, help="The same seed gives the same noise.")
        color_far: float = param(
            10.0, min=1.0, max=100.0, step=1.0, unit="m", help="Where the colors of the hits end."
        )

    def __init__(self, params: Any = None) -> None:
        super().__init__(params)
        self._random = np.random.default_rng(self.params.seed)
        # Compile now rather than during the first step.
        cast_cells(np.ones((1, 1), dtype=np.float32), 0.5, 0.5, np.zeros(1), 1.0)

    def params_changed(self, old: Any) -> None:
        if self.params.seed != old.seed:
            self._random = np.random.default_rng(self.params.seed)

    def step(self, inputs: Inputs, now: float) -> dict[str, Any] | None:
        state, track = inputs["true_state"], inputs["track"]
        if state is None or track is None:
            return None
        p = self.params
        forward = (inputs["car_specs"] or CarSpecs()).lidar_forward
        x, y = state.pose.to_map(np.array([forward, 0.0]))
        at = Pose(float(x), float(y), state.pose.heading)
        view = math.radians(p.field_of_view)
        # In a full circle, the last beam must not repeat the first.
        step = view / (p.beams if p.field_of_view >= 360 else p.beams - 1)
        angles = at.heading - view / 2 + step * np.arange(p.beams)
        ranges = cast(track, at, angles, p.max_range)
        hit = ranges < p.max_range
        if p.noise:
            ranges = ranges + p.noise * self._random.standard_normal(p.beams)
        whole = np.round(1000 * np.clip(ranges, 0.0, p.max_range)) / 1000
        ranges = np.where(hit, whole, p.max_range)
        ranges.setflags(write=False)
        dots = np.stack([np.cos(angles[hit]), np.sin(angles[hit])], axis=1) * ranges[hit, None]
        colors = Scale("LiDAR distance", ranges[hit], _RED_M, p.color_far, "m", log=True)
        return {
            "scan": Scan(ranges, -view / 2, step, p.max_range),
            "draw_lidar": Drawing((Shape("dots", dots + np.array([at.x, at.y]), colors, 4.0),)),
        }
