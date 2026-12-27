"""How far light travels before it hits a wall."""

from __future__ import annotations

import math

import numpy as np

from pyssarv.compute import kernel
from pyssarv.maps import Track
from pyssarv.messages import Pose

# Half a cell diagonal at each end of the distance between two cell centers.
_DIAGONALS = 1.4143
_NUDGE = 1e-6  # crosses into the next cell


def cast(track: Track, start: Pose, angles: np.ndarray, max_range: float) -> np.ndarray:
    """Meters to the nearest wall along each map angle, at most `max_range`."""
    column, row = track.to_cells(np.array([start.x, start.y]))
    turned = angles - track.origin.heading
    cells = cast_cells(
        track.distance, float(column), float(row), turned, max_range / track.resolution
    )
    return cells * track.resolution


@kernel
def cast_cells(
    distance: np.ndarray, column: float, row: float, angles: np.ndarray, limit: float
) -> np.ndarray:
    """The same in cells. Far from walls a ray jumps by the known distance, and next to them it
    goes from one cell to the next, so the result is exact.
    """
    height, width = distance.shape
    along_x, along_y = np.cos(angles), np.sin(angles)
    traveled = np.zeros(angles.size)
    result = np.full(angles.size, float(limit))
    active = np.arange(angles.size)
    with np.errstate(divide="ignore", invalid="ignore"):
        while active.size:
            dx, dy, t = along_x[active], along_y[active], traveled[active]
            x, y = column + t * dx, row + t * dy
            i, j = np.floor(x).astype(np.intp), np.floor(y).astype(np.intp)
            inside = (i >= 0) & (i < width) & (j >= 0) & (j < height)
            near = np.where(inside, distance[j * inside, i * inside], 0.0)
            hit = near <= 0
            result[active[hit]] = np.minimum(t[hit], limit)
            to_x = np.where(dx > 0, i + 1 - x, i - x) / dx
            to_y = np.where(dy > 0, j + 1 - y, j - y) / dy
            to_edge = np.fmin(np.where(dx == 0, np.inf, to_x), np.where(dy == 0, np.inf, to_y))
            t = t + np.maximum(near - _DIAGONALS, to_edge + _NUDGE)
            traveled[active] = t
            active = active[~hit & (t < limit)]
    return result


@cast_cells.loop
def _cast_cells_loop(distance, column, row, angles, limit):
    height, width = distance.shape
    result = np.empty(angles.size)
    for ray in range(angles.size):
        dx, dy = math.cos(angles[ray]), math.sin(angles[ray])
        t = 0.0
        while t < limit:
            x, y = column + t * dx, row + t * dy
            i, j = math.floor(x), math.floor(y)
            if i < 0 or i >= width or j < 0 or j >= height:
                break
            near = distance[j, i]
            if near <= 0:
                break
            to_edge = np.inf
            if dx > 0:
                to_edge = (i + 1 - x) / dx
            elif dx < 0:
                to_edge = (i - x) / dx
            if dy > 0:
                to_edge = min(to_edge, (j + 1 - y) / dy)
            elif dy < 0:
                to_edge = min(to_edge, (j - y) / dy)
            t += max(near - _DIAGONALS, to_edge + _NUDGE)
        result[ray] = min(t, limit)
    return result
