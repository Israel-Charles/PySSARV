"""Places to drive, and how they look from above."""

from __future__ import annotations

import math

import numpy as np
from figure import Figure, element

from pyssarv.car_specs import CarSpecs
from pyssarv.maps import Track
from pyssarv.messages import DriveCommand, Pose

CAR = CarSpecs()
FRONT, REAR, HALF = CAR.corners()[0, 0], CAR.corners()[1, 0], CAR.width / 2


def hall(length: float, width: float) -> Track:
    """A straight hall. It ends at x = `length`, and its middle is at y = 0."""
    free = np.zeros((round(width / 0.05) + 2, round(length / 0.05) + 2), dtype=bool)
    free[1:-1, 1:-1] = True
    return Track("hall", free, 0.05, Pose(-0.05, -width / 2 - 0.05, 0.0))


def on_the_line(track: Track, share: float) -> Pose:
    """A place on the middle of a track, facing along it."""
    line = track.centerline[:, :2]
    i = int(share * len(line))
    x, y = line[(i + 1) % len(line)] - line[i - 1]
    return Pose(*map(float, line[i]), math.atan2(y, x))


def along_the_line(track: Track, pose: Pose, speed: float) -> DriveCommand:
    """What a good driver asks for: a point on the middle of the track, 0.9 m ahead."""
    line = track.centerline[:, :2]
    nearest = int(np.hypot(*(line - pose[:2]).T).argmin())
    spacing = np.hypot(*(line[nearest] - line[nearest - 1]))
    target = line[(nearest + round(0.9 / spacing)) % len(line)] - pose[:2]
    bend = 2 * math.sin(math.atan2(target[1], target[0]) - pose.heading) / np.hypot(*target)
    return DriveCommand(speed, math.atan(CAR.wheelbase * bend))


class View:
    """A window onto the ground: a part of a figure, with x to the right and y up in meters."""

    def __init__(self, box: tuple[float, float, float, float], middle, scale: float,
                 turned: float = 0.0) -> None:  # fmt: skip
        """`box` is left, top, width and height. `turned` is the direction that points up."""
        self.box, self.scale = box, scale
        self.pose = Pose(*middle, turned - math.pi / 2 if turned else 0.0)
        self.parts = Figure(0, 0, "")

    def place(self, points) -> np.ndarray:
        """From meters to the figure."""
        seen = np.atleast_2d(self.pose.from_map(np.atleast_2d(np.asarray(points, float))))
        left, top, width, height = self.box
        return np.array([left + width / 2, top + height / 2]) + seen * (self.scale, -self.scale)

    def track(self, track: Track) -> None:
        """The ground of a generated track, and its walls."""
        line, width = track.centerline[:, :2], float(track.centerline[0, 2:].sum())
        for wide, color in ((width * self.scale + 10, "@wall"), (width * self.scale, "@surface")):
            self.parts.path(self.place(line), closed=True, stroke=color, stroke_width=wide,
                            stroke_linejoin="round")  # fmt: skip

    def walls(self, outline: np.ndarray) -> None:
        """Walls along the edge of the free ground."""
        self.path(outline, stroke="@wall", stroke_width=6, stroke_linejoin="round")

    def path(self, points, **attributes) -> None:
        self.parts.path(self.place(points), **attributes)

    def dot(self, point, **attributes) -> None:
        x, y = self.place(point)[0]
        self.parts.add("circle", cx=float(x), cy=float(y), **attributes)

    def car(self, pose: Pose, **attributes) -> None:
        self.path(pose.to_map(CAR.corners()), closed=True, stroke_linejoin="round",
                  **({"fill": "@orange"} | attributes))  # fmt: skip

    def moving_car(self, figure: Figure, name: str, seconds: float, times, poses, color) -> None:
        """A car that drives through the poses, and starts again."""
        headings = np.unwrap([pose.heading - self.pose.heading for pose in poses])
        steps = []
        for at, pose, heading in zip(times, poses, headings, strict=True):
            x, y = self.place(pose[:2])[0]
            steps.append((at, f"transform: translate({x:.1f}px, {y:.1f}px) "
                              f"rotate({-math.degrees(heading):.1f}deg)"))  # fmt: skip
        steps.append((seconds, steps[-1][1]))
        figure.animate(name, seconds, steps)
        ends = " ".join(f"{x:.1f},{y:.1f}" for x, y in CAR.corners() * (self.scale, -self.scale))
        self.parts.parts.append(element(
            "g", element("polygon", points=ends, fill=color, stroke="@surface",
                         stroke_width=1.5, stroke_linejoin="round"),
            class_=name, style=steps[-1][1]))  # fmt: skip

    def show(self, figure: Figure) -> None:
        """Put it into the figure, cut off at the edges of the window."""
        left, top, width, height = self.box
        figure.add("svg", "\n".join(self.parts.parts), x=left, y=top, width=width, height=height,
                   viewBox=f"{left:g} {top:g} {width:g} {height:g}")  # fmt: skip
