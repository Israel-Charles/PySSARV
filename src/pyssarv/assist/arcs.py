"""How far the car can go along a curve before its body touches something."""

from __future__ import annotations

import math

import numpy as np

from pyssarv.compute import kernel
from pyssarv.messages import Pose

_STRAIGHT = 1e-4  # 1/m: a curve this wide counts as straight
NOISE_M = 0.01  # how far a LiDAR hit may be off


@kernel
def free_distances(
    points: np.ndarray, curves: np.ndarray, front: float, rear: float, left: float, right: float
) -> tuple[np.ndarray, np.ndarray]:
    """Meters until the body touches a point, going forward along each curve.

    `points` are x and y from the rear axle, and a curve is 1 / radius, positive to the left. The
    body reaches from `rear` to `front` and from `-right` to `left`. Returns the distances, which
    are infinite if nothing is in the way, and the row of the point touched first, or -1.

    Seen from the car, a point moves on a circle around the center of the curve. It touches the
    body where that circle first enters the rectangle.
    """
    if not len(points):
        return np.full(curves.size, np.inf), np.full(curves.size, -1)
    x, y = points[:, 0], points[:, 1]
    travel = np.full((curves.size, x.size), np.inf)
    straight = np.abs(curves) < _STRAIGHT
    ahead = (y > -right) & (y < left) & (x > rear)
    travel[straight] = np.where(ahead, np.maximum(x - front, 0.0), np.inf)

    curve = np.where(straight, np.inf, curves)[:, None]
    radius, to_left = 1 / np.abs(curve), curve > 0
    inner, outer = np.where(to_left, left, right), np.where(to_left, right, left)
    beside = radius - np.where(to_left, y, -y)
    reach = np.hypot(x, beside)
    near = (reach > radius - inner) & (reach < np.hypot(max(front, -rear), radius + outer))
    row, point = np.nonzero(near & ~straight[:, None])
    radius, inner, outer = radius[row, 0], inner[row, 0], outer[row, 0]
    reach, angle = reach[row, point], np.arctan2(x[point], beside[row, point])
    # The angles at which the point is between the front and the rear, and between the sides.
    top, bottom = _arcsin(front / reach), _arcsin(rear / reach)
    wide = np.arccos(np.clip((radius - inner) / reach, -1.0, 1.0))
    narrow = np.arccos(np.clip((radius + outer) / reach, -1.0, 1.0))
    best = np.full(row.size, np.inf)
    for enter, leave in (
        (np.minimum(top, wide), np.maximum(bottom, narrow)),
        (np.minimum(top, -narrow), np.maximum(bottom, -wide)),
    ):
        turn = np.where((angle <= enter) & (angle >= leave), 0.0, (angle - enter) % math.tau)
        best = np.where(enter >= leave, np.minimum(best, turn), best)
    travel[row, point] = best * radius

    touched = travel.argmin(axis=1)
    distances = travel[np.arange(curves.size), touched]
    return distances, np.where(np.isfinite(distances), touched, -1)


def along(curve: float, distance: float) -> Pose:
    """Where the car is after driving this far along a curve, seen from where it was."""
    turned = curve * distance
    if abs(curve) < _STRAIGHT:
        return Pose(distance, 0.0, turned)
    return Pose(math.sin(turned) / curve, (1 - math.cos(turned)) / curve, turned)


def lane(curve: float, front: float, distance: float, half: float) -> np.ndarray:
    """The ground the car's front covers over `distance` meters of a curve, as an outline."""
    turned = np.linspace(0.0, distance, 17)
    sides = np.array([[half], [-half]])
    if abs(curve) < _STRAIGHT:
        edges = np.stack([np.tile(front + turned, (2, 1)), np.tile(sides, (1, turned.size))], -1)
    else:
        c, s = np.cos(curve * turned), np.sin(curve * turned)
        x, y = front, sides - 1 / curve
        edges = np.stack([c * x - s * y, s * x + c * y + 1 / curve], axis=-1)
    return np.concatenate([edges[0], edges[1][::-1]])


def room_beside(points: np.ndarray, front: float, rear: float, half: float) -> tuple[float, float]:
    """The room beside the car on the left and on the right, less the noise of the LiDAR."""
    y = points[(points[:, 0] > rear) & (points[:, 0] < front), 1]
    left, right = y[y > 0].min(initial=math.inf), -y[y <= 0].max(initial=-math.inf)
    return float(left) - half - NOISE_M, float(right) - half - NOISE_M


def _arcsin(value):
    return np.arcsin(np.clip(value, -1.0, 1.0))


@free_distances.loop
def _free_distances_loop(points, curves, front, rear, left, right):
    distances = np.full(curves.size, np.inf)
    touched = np.full(curves.size, -1)
    for i in range(curves.size):
        curve = curves[i]
        straight = abs(curve) < _STRAIGHT
        radius = np.inf if straight else 1 / abs(curve)
        inner, outer = (left, right) if curve > 0 else (right, left)
        farthest = math.hypot(max(front, -rear), radius + outer)
        for j in range(len(points)):
            x, y = points[j, 0], points[j, 1]
            if straight:
                if -right < y < left and x > rear and max(x - front, 0.0) < distances[i]:
                    distances[i], touched[i] = max(x - front, 0.0), j
                continue
            if curve < 0:
                y = -y
            reach = math.hypot(x, radius - y)
            if not radius - inner < reach < farthest:
                continue
            angle = math.atan2(x, radius - y)
            top = math.asin(max(-1.0, min(1.0, front / reach)))
            bottom = math.asin(max(-1.0, min(1.0, rear / reach)))
            wide = math.acos(max(-1.0, min(1.0, (radius - inner) / reach)))
            narrow = math.acos(max(-1.0, min(1.0, (radius + outer) / reach)))
            for enter, leave in (
                (min(top, wide), max(bottom, narrow)),
                (min(top, -narrow), max(bottom, -wide)),
            ):
                if enter < leave:
                    continue
                turn = 0.0 if leave <= angle <= enter else (angle - enter) % math.tau
                if turn * radius < distances[i]:
                    distances[i], touched[i] = turn * radius, j
    return distances, touched
