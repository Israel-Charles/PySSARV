"""What happens where the car touches a wall."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

import numpy as np

from pyssarv.maps import Track
from pyssarv.messages import Pose, wrap

if TYPE_CHECKING:
    from pyssarv.sim.physics import Motion

_CLOSE_ENOUGH_M = 1e-5
_TOO_DEEP_M = 0.01  # only a car that was made bigger gets here, and it may drive out freely
_SAME_WALL = 0.9  # cosine of the angle between two ways out
_TRIES = 6  # a car in a corner is pushed by one wall, then by the other


def depth(track: Track, at: Pose | Motion, outline: np.ndarray) -> float:
    """How deep the car is in a wall, in meters. Below zero is the space left."""
    return float(track.depth(_on_map(at, outline)).max())


def stop(track: Track, before: Motion, after: Motion, outline: np.ndarray) -> tuple[Motion, bool]:
    """Stand still where the car was, if it would get deeper into a wall.

    Returns the motion, and whether the car touches a wall.
    """
    deep = depth(track, after, outline)
    if deep <= 0:
        return after, False
    was = depth(track, before, outline)
    if deep < was or was > _TOO_DEEP_M:
        return after, False
    return _at_rest(before), True


def slide(
    track: Track,
    before: Motion,
    after: Motion,
    outline: np.ndarray,
    friction: float,
    weight: tuple[float, float],
) -> tuple[Motion, bool]:
    """Let the wall push the car back, and slow it down by friction.

    `weight` is how far the center of mass is ahead of the rear axle, and how far the mass is
    spread around it. Returns the motion, and whether the car touches a wall.
    """
    ahead, spread = weight
    motion = after
    for _ in range(_TRIES):
        points = _on_map(motion, outline)
        depths = track.depth(points)
        deep = float(depths.max())
        if deep <= _CLOSE_ENOUGH_M:
            return motion, motion is not after
        points, depths = points[depths > 0], depths[depths > 0]
        ways = track.way_out(points)
        way = ways[depths.argmax()]
        nx, ny = map(float, way)
        if nx == ny == 0:
            break
        # A flat side is pushed at the middle of the part that touches this wall.
        shares = np.where(ways @ way > _SAME_WALL, depths, 0.0)
        at_x, at_y = map(float, shares @ points / shares.sum())
        c, s = math.cos(motion.heading), math.sin(motion.heading)
        middle_x, middle_y = motion.x + c * ahead, motion.y + s * ahead
        rx, ry = at_x - middle_x, at_y - middle_y
        side = motion.side + ahead * motion.yaw_rate  # of the center of mass
        vx, vy = c * motion.forward - s * side, s * motion.forward + c * side
        turn = motion.yaw_rate

        # A push at the touching point moves the car and turns it. The mass itself cancels out.
        def give(px: float, py: float, rx: float = rx, ry: float = ry) -> tuple[float, float]:
            lever = (rx * py - ry * px) / spread**2
            return lever, 1.0 + lever * (rx * py - ry * px)

        lever, easy = give(nx, ny)
        into = -((vx - turn * ry) * nx + (vy + turn * rx) * ny)
        if into > 0:
            push = into / easy
            along_x, along_y = -ny, nx
            lever_along, easy_along = give(along_x, along_y)
            along = (vx - turn * ry) * along_x + (vy + turn * rx) * along_y
            most = friction * push
            drag = max(-most, min(most, -along / easy_along))
            vx += push * nx + drag * along_x
            vy += push * ny + drag * along_y
            turn += push * lever + drag * lever_along

        moved = deep / easy
        heading = wrap(motion.heading + moved * lever)
        c, s = math.cos(heading), math.sin(heading)
        motion = motion._replace(
            x=middle_x + moved * nx - c * ahead,
            y=middle_y + moved * ny - s * ahead,
            heading=heading,
            forward=c * vx + s * vy,
            side=c * vy - s * vx - ahead * turn,
            yaw_rate=turn,
        )
    left = depth(track, motion, outline)
    if left > _TOO_DEEP_M:
        was = depth(track, before, outline)
        if was <= _TOO_DEEP_M:
            return _at_rest(before), True
        if left >= was:
            return after, True
    return motion, True


def _at_rest(motion: Motion) -> Motion:
    return motion._replace(forward=0.0, side=0.0, yaw_rate=0.0)


def _on_map(at: Pose | Motion, outline: np.ndarray) -> np.ndarray:
    return Pose(at.x, at.y, at.heading).to_map(outline)
