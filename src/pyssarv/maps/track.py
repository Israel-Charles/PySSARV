"""A track: which places are free, and how far each is from a wall."""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from functools import cached_property

import numpy as np
from scipy import ndimage

from pyssarv.compute import kernel
from pyssarv.messages import Pose

log = logging.getLogger(__name__)

Line = tuple[tuple[float, float], tuple[float, float]]

_MARGIN = 2  # cells of wall around the map


@kernel
def interpolate(values: np.ndarray, cells: np.ndarray) -> np.ndarray:
    """Values between those at whole columns and rows. Off the edge, they stay the same."""
    height, width = values.shape
    x = np.minimum(np.maximum(cells[:, 0], 0), width - 1.001)
    y = np.minimum(np.maximum(cells[:, 1], 0), height - 1.001)
    column, row = x.astype(np.intp), y.astype(np.intp)
    x, y = x - column, y - row
    first = row * width + column
    low = values.take(first) * (1 - x) + values.take(first + 1) * x
    high = values.take(first + width) * (1 - x) + values.take(first + width + 1) * x
    return low * (1 - y) + high * y


@interpolate.loop
def _interpolate_loop(values, cells):
    height, width = values.shape
    result = np.empty(len(cells))
    for i in range(len(cells)):
        x = min(max(cells[i, 0], 0.0), width - 1.001)
        y = min(max(cells[i, 1], 0.0), height - 1.001)
        column, row = int(x), int(y)
        x, y = x - column, y - row
        low = values[row, column] * (1 - x) + values[row, column + 1] * x
        high = values[row + 1, column] * (1 - x) + values[row + 1, column + 1] * x
        result[i] = low * (1 - y) + high * y
    return result


class MapError(Exception):
    """A map cannot be read, written or used."""


@dataclass(frozen=True, eq=False)
class Track:
    """An occupancy grid with its place in the world.

    `free` has one row per y, with the lowest y first, and one column per x. `origin` is the
    pose of the corner of cell `[0, 0]`, as in a ROS map file.
    """

    name: str
    free: np.ndarray
    resolution: float  # meters per cell
    origin: Pose = field(default_factory=lambda: Pose(0.0, 0.0, 0.0))
    start_line: Line | None = None  # its left and right end, seen in the driving direction
    centerline: np.ndarray | None = field(default=None, repr=False)  # x, y, width right and left

    def __post_init__(self) -> None:
        if self.free.ndim != 2 or self.free.dtype != np.bool_:
            raise MapError("a map needs a two-dimensional grid of true and false")
        if not self.free.any():
            raise MapError("the map has no free space")
        if not (math.isfinite(self.resolution) and self.resolution > 0):
            raise MapError(f"the resolution must be above 0, not {self.resolution}")
        self.free.setflags(write=False)

    @cached_property
    def distance(self) -> np.ndarray:
        """Cells from each cell's center to that of the nearest wall. Outside counts as wall."""
        cells = ndimage.distance_transform_edt(np.pad(self.free, 1))[1:-1, 1:-1]
        return np.ascontiguousarray(cells, dtype=np.float32)

    def to_cells(self, points: np.ndarray) -> np.ndarray:
        """Map points, one per row, as fractional column and row."""
        c, s = math.cos(self.origin.heading), math.sin(self.origin.heading)
        moved = np.asarray(points, dtype=float) - (self.origin.x, self.origin.y)
        return moved @ np.array([[c, -s], [s, c]]) / self.resolution

    def is_free(self, points: np.ndarray) -> np.ndarray:
        """Whether each map point is in free space."""
        cells = np.floor(self.to_cells(points)).astype(int)
        height, width = self.free.shape
        column, row = cells[..., 0], cells[..., 1]
        inside = (column >= 0) & (column < width) & (row >= 0) & (row < height)
        return inside & self.free[np.clip(row, 0, height - 1), np.clip(column, 0, width - 1)]

    def clearance(self, points: np.ndarray) -> np.ndarray:
        """Roughly how far each map point is from a wall, in meters."""
        cells = np.floor(self.to_cells(points)).astype(int)
        height, width = self.free.shape
        row, column = np.clip(cells[..., 1], 0, height - 1), np.clip(cells[..., 0], 0, width - 1)
        return np.where(self.is_free(points), self.distance[row, column] * self.resolution, 0.0)

    @cached_property
    def depths(self) -> np.ndarray:
        """Cells from each cell's center to the edge of the wall: above zero in walls."""
        free = np.pad(self.free, _MARGIN)
        inside = ndimage.distance_transform_edt(~free)
        outside = ndimage.distance_transform_edt(free)
        return np.where(free, 0.5 - outside, inside - 0.5)

    def depth(self, points: np.ndarray) -> np.ndarray:
        """How deep each map point is in a wall, in meters. Below zero is the distance to a wall.

        Values between cell centers are interpolated, so a slanted wall has no steps. The edge may
        be up to half a cell from that of the map's cells.
        """
        cells = self.to_cells(points) + (_MARGIN - 0.5)
        depths = interpolate(self.depths, cells.reshape(-1, 2))
        return depths.reshape(cells.shape[:-1]) * self.resolution

    def way_out(self, points: np.ndarray) -> np.ndarray:
        """Where `depth` drops fastest at each map point: length 1, or 0 if it does not."""
        r = self.resolution
        around = self.depth(points[:, None] + np.array([(-r, 0.0), (0.0, -r), (r, 0.0), (0.0, r)]))
        falls = around[:, :2] - around[:, 2:]
        lengths = np.sqrt((falls * falls).sum(axis=1, keepdims=True))
        return np.where(lengths > 1e-9, falls / np.maximum(lengths, 1e-9), 0.0)

    @cached_property
    def start(self) -> Pose:
        """Where a car starts: on the start line, or in the widest place if that is in a wall."""
        if self.start_line:
            (left_x, left_y), (right_x, right_y) = self.start_line
            heading = math.atan2(right_x - left_x, left_y - right_y)
            middle = (left_x + right_x) / 2, (left_y + right_y) / 2
            if self.is_free(np.array(middle)):
                return Pose(*middle, heading)
            log.warning("the start line of '%s' is not on the track", self.name)
        return self._widest_place()

    def _widest_place(self) -> Pose:
        labels, count = ndimage.label(self.free)
        largest = 1 + int(np.argmax(np.bincount(labels.ravel())[1:])) if count > 1 else 1
        inside = np.where(labels == largest, self.distance, 0.0)
        row, column = np.unravel_index(int(np.argmax(inside)), inside.shape)
        c, s = math.cos(self.origin.heading), math.sin(self.origin.heading)
        x, y = (column + 0.5) * self.resolution, (row + 0.5) * self.resolution
        x, y = self.origin.x + c * x - s * y, self.origin.y + s * x + c * y
        # Face the way with the longest view.
        angles = np.linspace(-math.pi, math.pi, 72, endpoint=False)
        steps = np.arange(0.0, 0.5 * math.hypot(*self.free.shape), 0.5) * self.resolution
        rays = np.stack([np.cos(angles), np.sin(angles)], axis=1)
        seen = self.is_free((x, y) + steps[None, :, None] * rays[:, None, :])
        view = np.where(seen.all(axis=1), steps.size, np.argmin(seen, axis=1))
        return Pose(float(x), float(y), float(angles[int(np.argmax(view))]))
