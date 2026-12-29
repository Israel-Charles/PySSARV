"""The figures of the guide to the potential field."""

from __future__ import annotations

import math

import numpy as np
from figure import Figure, arrow
from following import LIDAR, before_a_bend, drive
from gaps import Box, draw_hall, hall_with, seen_from
from scene import CAR, View

from pyssarv.driver import View as Seen
from pyssarv.driver._direction import ahead, ends
from pyssarv.driver.potential_field import PotentialField, push_of
from pyssarv.maps import TrackOptions, generate
from pyssarv.messages import Pose

PULL = PotentialField().params.pull


def forces(view: View, figure: Figure, pose: Pose, now: Seen, size: float) -> np.ndarray:
    """The hits that push, and the three arrows. Returns the sum of all forces."""
    p = PotentialField().params
    angles, ranges = ahead(now.scan, p.view, now.scan.max_range)
    push = push_of(angles, ranges, p.reach, now.scan.step)
    near = ranges < p.reach
    for point in pose.to_map(ends(CAR, angles[near], ranges[near]))[::8]:
        view.dot(point, r=3, fill="@danger")
    view.car(pose, opacity=0.85)
    total = push + np.array([p.pull, 0.0])
    start = pose.to_map(LIDAR[None])[0]
    for force, color in (((p.pull, 0.0), "@quiet"), (push, "@danger"), (total, "@blue")):
        end = pose.to_map((LIDAR + size * np.array(force))[None])[0]
        if np.hypot(*(end - start)) * view.scale > 14:
            arrow(view.parts, *view.place([start, end]), color)
    return total


def legend(figure: Figure, y: float) -> None:
    for x, color, words in ((24, "@quiet", "pull of the way ahead"),
                            (222, "@danger", "push of all hits"),
                            (380, "@blue", "both together: go this way")):  # fmt: skip
        figure.add("rect", x=x, y=y - 11, width=12, height=12, rx=3, fill=color)
        figure.text(x + 18, y, words, class_="small")


def push_and_pull() -> None:
    """The forces beside a wall, and before a bend."""
    figure = Figure(760, 372, "Hits push the car away, and the way ahead pulls it")
    boxes: list[Box] = []
    pose = Pose(3.0, 0.55, 0.0)
    now = seen_from(hall_with(boxes, 12.0, 2.6), pose)
    view = View((24.0, 48.0, 350.0, 276.0), (3.6, 0.0), 100.0)
    draw_hall(view, boxes, 12.0, 2.6)
    total = forces(view, figure, pose, now, 0.42)
    assert total[1] < 0 < total[0]
    view.show(figure)
    figure.text(24, 34, "Close to the left wall", class_="strong")
    now, pose, track = before_a_bend()
    view = View((386.0, 48.0, 350.0, 276.0), pose.to_map(((1.0, -0.4),))[0], 88.0, pose.heading)
    view.track(track)
    forces(view, figure, pose, now, 0.42)
    view.show(figure)
    figure.text(386, 34, "Before a bend to the right", class_="strong")
    legend(figure, 352)
    figure.save("push_and_pull")


def pull_left(now: Seen) -> float:
    """How much of the pull the hits leave, forward."""
    p = PotentialField().params
    angles, ranges = ahead(now.scan, p.view, now.scan.max_range)
    return float(p.pull + push_of(angles, ranges, p.reach, now.scan.step)[0])


def stuck_before_a_box() -> None:
    """A box straight ahead takes the pull away. Beside it, the car finds its way."""
    figure = Figure(760, 316, "Straight before a box, push and pull cancel each other")
    length, width = 12.0, 3.0
    for column, (title, y) in enumerate([("The box is straight ahead", 0.0),
                                         ("The box is 25 cm to the side", -0.25)]):  # fmt: skip
        boxes = [(4.0, 4.4, y - 0.2, y + 0.2)]
        track = hall_with(boxes, length, width)
        seen = drive(track, Pose(0.8, 0.0, 0.0), 6.0, "potential_field", speed=2.0)
        gone = seen[-1]["pose"].x > 5
        assert gone == bool(column)
        left = 24.0 + 362 * column
        view = View((left, 48.0, 350.0, 224.0), (3.3, 0.0), 72.0)
        draw_hall(view, boxes, length, width)
        way = np.array([one["pose"][:2] for one in seen])
        view.path(way[::4], stroke="@orange", stroke_width=2, stroke_dasharray="5 4")
        if column:
            k = int(np.abs(way[:, 0] - 3.0).argmin())
        else:  # where nothing is left of the pull
            k = next(i for i, one in enumerate(seen) if pull_left(one["view"]) < 0.05)
        forces(view, figure, seen[k]["pose"], seen[k]["view"], 0.4)
        view.show(figure)
        figure.text(left, 34, title, class_="strong")
    legend(figure, 298)
    figure.save("stuck_before_a_box")


def pulls() -> None:
    """The way around a track with a weak, a normal and a strong pull."""
    track = generate(TrackOptions(seed=3, length=30.0, width=1.2))
    line = track.centerline[:, :2]
    middle, size = (line.min(axis=0) + line.max(axis=0)) / 2, np.ptp(line, axis=0) + 1.5
    figure = Figure(760, 216, "A weak, a normal and a strong pull, on the same track")
    for column, pull in enumerate((1.0, PULL, 6.0)):
        left = 24.0 + 240 * column
        seen = drive(track, track.start, 11.6, "potential_field", speed=3.0, pull=pull)
        box = (left, 48.0, 232.0, 150.0)
        view = View(box, middle, float(min(np.array(box[2:]) / size)))
        view.track(track)
        view.path([one["pose"][:2] for one in seen[::3]], stroke="@blue", stroke_width=2.5)
        view.show(figure)
        steering = np.array([one["steering"] for one in seen])
        restless = math.degrees(np.abs(np.diff(steering)).sum()) / 11.6
        figure.text(left, 34, f"pull {pull:g}", class_="strong")
        figure.text(left + 72, 34, f"turns {restless:.0f}° per second", "@quiet", class_="small")
    figure.save("pulls")


FIGURES = (push_and_pull, stuck_before_a_box, pulls)
