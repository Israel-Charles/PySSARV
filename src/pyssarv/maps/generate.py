"""Random closed tracks. The same options always give the same track."""

from __future__ import annotations

import numpy as np
from scipy import ndimage
from scipy.interpolate import BSpline
from scipy.spatial import cKDTree

from pyssarv.core import Params, param
from pyssarv.maps.track import MapError, Track
from pyssarv.messages import Pose

_SPACING_M = 0.1  # between centerline points
_MARGIN_M = 0.5  # solid border around the track
_WALL_M = 0.3  # least thickness between two parts of the track
_INNER_RADIUS_M = 0.6  # least radius of an inside wall
_SMOOTHING_M = (0.2, 0.4, 0.7, 1.0, 1.4, 1.9, 2.5)  # tried in turn until corners are wide enough
_TRIES = 100


class TrackOptions(Params):
    """What a generated track looks like."""

    seed: int = param(1, min=0, max=999_999, help="Each seed gives another track.")
    length: float = param(60.0, min=20.0, max=200.0, step=5.0, unit="m", help="Lap length.")
    width: float = param(2.0, min=1.2, max=5.0, step=0.1, unit="m", help="Wall to wall.")
    bends: float = param(0.7, min=0.0, max=1.0, step=0.05, help="How winding the track is.")


def generate(options: TrackOptions | None = None, name: str | None = None) -> Track:
    """Draw a smooth closed curve past random points, and clear a track along it."""
    options = options or TrackOptions()
    random = np.random.default_rng(options.seed)
    bends = options.bends
    for _ in range(_TRIES):
        line = _curve(random, options.length, bends)
        for smoothing in _SMOOTHING_M:
            smooth, curvature = _smoothed(line, options.length, smoothing)
            if np.abs(curvature).max() < 1 / (options.width / 2 + _INNER_RADIUS_M):
                if _room_between_parts(smooth, options.width):
                    return _carve(smooth, curvature, options, name or f"generated_{options.seed}")
                break
        bends *= 0.99  # ask for a little less each time
    raise MapError("no track fits these options: make it longer or narrower")


def _curve(random: np.random.Generator, length: float, bends: float) -> np.ndarray:
    """A closed curve with evenly spaced points."""
    corners = _loop_through(_scattered(random, 5 + round(bends * length / 4)))
    knots = np.vstack([corners, corners[:3]])  # repeated, so that the curve closes
    curve = BSpline(np.arange(len(knots) + 4.0), knots, 3)
    points = curve(np.linspace(3, 3 + len(corners), 4000))
    return _evenly_spaced(points, length)


def _evenly_spaced(points: np.ndarray, length: float) -> np.ndarray:
    """Points along a closed curve whose last point repeats the first, scaled to `length`."""
    steps = np.linalg.norm(np.diff(points, axis=0), axis=1)
    along = np.concatenate([[0.0], np.cumsum(steps)])
    even = np.linspace(0, along[-1], round(length / _SPACING_M), endpoint=False)
    line = np.stack([np.interp(even, along, column) for column in points.T], axis=1)
    return line * length / along[-1]


def _smoothed(line: np.ndarray, length: float, amount: float) -> tuple[np.ndarray, np.ndarray]:
    """The curve with corners rounded over `amount` meters, and its curvature."""
    line = ndimage.gaussian_filter1d(line, amount / _SPACING_M, axis=0, mode="wrap")
    line = _evenly_spaced(np.vstack([line, line[:1]]), length)
    ahead, behind = np.roll(line, -3, axis=0) - line, line - np.roll(line, 3, axis=0)
    turn = np.arctan2(
        behind[:, 0] * ahead[:, 1] - behind[:, 1] * ahead[:, 0], (behind * ahead).sum(axis=1)
    )
    return line, turn / (3 * _SPACING_M)


def _scattered(random: np.random.Generator, count: int) -> np.ndarray:
    """Points spread over a rectangle, none close to another."""
    shape = (1.0, random.uniform(0.5, 1.0))
    points = [random.uniform((0, 0), shape)]
    while len(points) < count:  # of a few candidates, keep the one farthest from the others
        options = random.uniform((0, 0), shape, size=(8, 2))
        gaps = np.linalg.norm(options[:, None] - np.array(points), axis=2).min(axis=1)
        points.append(options[int(np.argmax(gaps))])
    return np.array(points)


def _loop_through(points: np.ndarray) -> np.ndarray:
    """Order the points into a short loop, which therefore does not cross itself."""
    count = len(points)
    apart = np.linalg.norm(points[:, None] - points, axis=2)
    order = np.arange(count)
    improved = True
    while improved:
        improved = False
        for i in range(count - 2):
            # Gain from reversing the part between i and each later point.
            a, b, later = order[i], order[i + 1], np.arange(i + 2, count)
            c, d = order[later], order[(later + 1) % count]
            gain = apart[a, b] + apart[c, d] - apart[a, c] - apart[b, d]
            best = int(np.argmax(gain))
            if gain[best] > 1e-9:
                j = later[best]
                order[i + 1 : j + 1] = order[i + 1 : j + 1][::-1].copy()
                improved = True
    return points[order]


def _room_between_parts(line: np.ndarray, width: float) -> bool:
    # Parts that are far apart along the lap must not come close to each other.
    gap = width + _WALL_M
    pairs = cKDTree(line).query_pairs(gap, output_type="ndarray")
    apart = np.abs(pairs[:, 0] - pairs[:, 1])
    apart = np.minimum(apart, len(line) - apart) * _SPACING_M
    return bool(apart.max(initial=0.0) < gap * np.pi / 2)


def _carve(line: np.ndarray, curvature: np.ndarray, options: TrackOptions, name: str) -> Track:
    resolution = 0.05
    border = options.width / 2 + _MARGIN_M
    corner = np.floor((line.min(axis=0) - border) / resolution) * resolution
    width, height = np.ceil((line.max(axis=0) + border - corner) / resolution).astype(int)
    solid = np.ones((height, width), dtype=bool)
    ends = np.roll(line, -1, axis=0)
    dense = np.concatenate([line + share * (ends - line) for share in (0.0, 0.25, 0.5, 0.75)])
    column, row = np.floor((dense - corner) / resolution).astype(int).T
    solid[row, column] = False
    free = ndimage.distance_transform_edt(solid) * resolution < options.width / 2

    # Start on the straightest part.
    window = round(4.0 / _SPACING_M)
    start = int(np.argmin(ndimage.uniform_filter1d(np.abs(curvature), window, mode="wrap")))
    line = np.roll(line, -start, axis=0)
    ahead = line[1] - line[-1]
    left = np.array([-ahead[1], ahead[0]]) / np.linalg.norm(ahead) * options.width / 2
    half = np.full((len(line), 1), options.width / 2)
    return Track(
        name=name,
        free=free,
        resolution=resolution,
        origin=Pose(round(float(corner[0]), 6), round(float(corner[1]), 6), 0.0),
        start_line=(tuple(map(float, line[0] + left)), tuple(map(float, line[0] - left))),
        centerline=np.hstack([line, half, half]),
    )
