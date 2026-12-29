"""The figures of the guide to following gaps."""

from __future__ import annotations

import dataclasses
import math

import numpy as np
from figure import Figure
from following import LIDAR, drive, view_of
from scene import CAR, HALF, View, hall

from pyssarv.driver import View as Seen
from pyssarv.driver._direction import ahead, ends, farthest_beam
from pyssarv.driver.disparity_extender import DisparityExtender, extended
from pyssarv.driver.follow_gap import FollowGap
from pyssarv.maps import Track
from pyssarv.messages import Pose
from pyssarv.sim import Simulation

Box = tuple[float, float, float, float]  # from one x to another, and from one y to another


def hall_with(boxes: list[Box], length: float, width: float) -> Track:
    """A straight hall with boxes on the floor. Its middle is at y = 0."""
    track = hall(length, width)
    free = track.free.copy()
    for x1, x2, y1, y2 in boxes:
        rows, columns = ((np.array(two) / 0.05).round().astype(int) + 1
                         for two in ((y1 + width / 2, y2 + width / 2), (x1, x2)))  # fmt: skip
        free[slice(*rows), slice(*columns)] = False
    return dataclasses.replace(track, free=free)


def draw_hall(view: View, boxes: list[Box], length: float, width: float) -> None:
    side = width / 2
    view.path([[0, -side], [length, -side], [length, side], [0, side]], closed=True,
              fill="@surface")  # fmt: skip
    for y in (-side, side):
        view.walls(np.array([[0, y], [length, y]]))
    for x1, x2, y1, y2 in boxes:
        view.path([[x1, y1], [x2, y1], [x2, y2], [x1, y2]], closed=True, fill="@solid",
                  stroke="@wall", stroke_width=4)  # fmt: skip


def seen_from(track: Track, pose: Pose) -> Seen:
    """What a driver knows that stands there."""
    sim = Simulation(track)
    sim.runtime.advance(0.02)
    sim.place(pose)
    sim.runtime.advance(0.05)
    return view_of(sim)


def past_boxes() -> None:
    """Both drivers between boxes."""
    boxes = [(3.6, 4.0, -0.55, -0.15), (6.4, 6.8, 0.1, 0.5), (9.2, 9.6, -0.7, -0.3),
             (9.2, 9.6, 0.85, 1.25)]  # fmt: skip
    length, width, seconds = 14.0, 2.6, 4.2
    track = hall_with(boxes, length + 6, width)
    figure = Figure(760, 418, "Two drivers find their way between boxes")
    for row, (method, name) in enumerate([
        ("follow_gap", "follow_gap"), ("disparity_extender", "disparity_extender"),
    ]):  # fmt: skip
        top = 48.0 + 190 * row
        seen = drive(track, Pose(0.4, 0.0, 0.0), seconds, method, speed=3.0)
        assert seen[-1]["contacts"] == 0 and seen[-1]["pose"].x > 10
        view = View((24.0, top, 712.0, 150.0), (6.9, 0.0), 52.0)
        draw_hall(view, boxes, length + 6, width)
        poses = [one["pose"] for one in seen]
        view.path([pose[:2] for pose in poses[::4]], stroke="@blue", stroke_width=2.5)
        view.moving_car(figure, f"box{row}", seconds, [0.02 * k for k in range(0, len(seen), 5)],
                        poses[::5], "@orange")  # fmt: skip
        view.show(figure)
        figure.text(24, top - 12, name, class_="strong")
    figure.save("past_boxes")


SCENE = [(3.9, 4.3, -0.45, -0.05)], 12.0, 2.6


def bubble_and_gap() -> None:
    """The steps of `follow_gap`, one after the other."""
    boxes, length, width = SCENE
    pose = Pose(2.75, -0.1, 0.0)
    now = seen_from(hall_with(boxes, length, width), pose)
    driver = FollowGap()
    toward, (gap, bubble, line, _) = driver.direction(now)
    assert toward > 0
    angles, ranges = ahead(now.scan, driver.params.view, driver.params.farthest)
    points = pose.to_map(ends(CAR, angles, ranges))
    lidar = pose.to_map(LIDAR[None])[0]
    figure = Figure(760, 290, "Hide the nearest hit, find the widest gap, and aim at its middle")
    for column, title in enumerate(("1. What it sees", "2. The bubble", "3. The widest gap")):
        left = 24.0 + 240 * column
        view = View((left, 48.0, 232.0, 220.0), (3.95, 0.0), 80.0)
        draw_hall(view, boxes, length, width)
        if column == 0:
            for point in points[::24]:
                view.path([lidar, point], stroke="@blue", stroke_width=1, opacity=0.5)
        if column == 2:
            view.path(pose.to_map(gap.points), closed=True, fill="@clear")
        if column:
            view.path(pose.to_map(bubble.points), closed=True, fill="@blocked")
        for point in points[::6]:
            view.dot(point, r=2.5, fill="@blue")
        view.car(pose)
        if column == 2:
            view.path(pose.to_map(line.points), stroke="@orange", stroke_width=3)
        view.show(figure)
        figure.text(left, 34, title, class_="strong")
    figure.save("bubble_and_gap")


def wider_than_a_beam() -> None:
    """A beam passes an edge that the car does not."""
    boxes, length, width = [(3.6, 4.4, -1.3, 0.0)], 12.0, 2.6
    pose = Pose(1.6, -0.35, 0.0)
    now = seen_from(hall_with(boxes, length, width), pose)
    angles, ranges = ahead(now.scan, 180.0, 10.0)
    driver = DisparityExtender()
    beyond = driver.direction(now)[0]
    free = np.flatnonzero(ranges > 3.0)
    beam = float(angles[free[0]])  # the first one that passes the box
    lidar = pose.to_map(LIDAR[None])[0]
    figure = Figure(760, 292, "The beam passes the box, but the car would hit it")
    for column, (title, toward) in enumerate([
        ("A beam fits", beam), ("The car fits", beyond),
    ]):  # fmt: skip
        left = 24.0 + 362 * column
        view = View((left, 48.0, 350.0, 220.0), (3.05, 0.0), 84.0)
        draw_hall(view, boxes, length, width)
        way = pose.heading + toward
        end = lidar + 6 * np.array([math.cos(way), math.sin(way)])
        reach = (boxes[0][0] - lidar[0]) / math.cos(way)
        place = lidar + (reach + 0.1) * np.array([math.cos(way), math.sin(way)])
        there = Pose(*(place - np.array([math.cos(way), math.sin(way)]) * LIDAR[0]), way)
        body = there.to_map(CAR.outline(0.02))
        hits_box = ((body[:, 0] > boxes[0][0]) & (body[:, 1] < boxes[0][3])).any()
        assert hits_box == (column == 0)
        view.path([lidar, end], stroke="@danger" if hits_box else "@blue", stroke_width=2.5)
        view.car(there, opacity=0.45, stroke="@danger" if hits_box else "@orange", stroke_width=2)
        view.car(pose)
        view.show(figure)
        figure.text(left, 34, title, class_="strong")
        words = "and the car hits the corner" if hits_box else "with the room it needs beside it"
        figure.text(left + 105, 34, words, "@quiet")
    figure.save("wider_than_a_beam")


def extended_edges() -> None:
    """The distances before and after making the edges wider."""
    boxes, length, width = SCENE
    pose = Pose(1.9, -0.1, 0.0)
    now = seen_from(hall_with(boxes, length, width), pose)
    driver = DisparityExtender()
    p = driver.params
    angles, ranges = ahead(now.scan, p.view, p.farthest)
    edges = np.flatnonzero(np.abs(np.diff(ranges)) > p.jump)
    reach = extended(ranges, edges, HALF + p.margin, now.scan.step)
    beam = farthest_beam(reach)
    figure = Figure(760, 372, "The same scan with its edges made wider, from above and by angle")
    view = View((24.0, 48.0, 330.0, 300.0), (4.3, 0.0), 62.0)
    draw_hall(view, boxes, length, width)
    points = pose.to_map(ends(CAR, angles, reach))
    lidar = pose.to_map(LIDAR[None])[0]
    view.path(np.concatenate([[lidar], points]), closed=True, fill="@clear")
    view.path([lidar, points[beam]], stroke="@orange", stroke_width=3)
    near = np.where(ranges[edges] < ranges[edges + 1], edges, edges + 1)
    for point in pose.to_map(ends(CAR, angles[near], ranges[near])):
        view.dot(point, r=5, fill="@danger")
    view.car(pose)
    view.show(figure)
    figure.text(24, 34, "Where the car can go", class_="strong")

    left, right, top, bottom, most = 420.0, 736.0, 62.0, 300.0, 10.0
    figure.text(left, 34, "The same, beam by beam", class_="strong")

    def at(angle, meters) -> np.ndarray:
        across = left + (90 - np.degrees(angle)) / 180 * (right - left)
        return np.stack([across, bottom - np.minimum(meters, most) / most * (bottom - top)], -1)

    ends_of = np.radians([-90.0, 90.0])
    for meters in (0, 2, 4, 6, 8, 10):
        figure.path(at(ends_of, np.full(2, meters)), stroke="@line")
        figure.text(left - 10, float(at(0.0, meters)[1]) + 5, str(meters), "@quiet",
                    text_anchor="end", class_="small")  # fmt: skip
    for angle, words in ((-90, "right"), (0, "ahead"), (90, "left")):
        figure.text(float(at(math.radians(angle), 0)[0]), bottom + 22, words, "@quiet",
                    text_anchor="middle", class_="small")  # fmt: skip
    figure.path(at(angles, ranges), stroke="@quiet", stroke_width=2, stroke_dasharray="4 3")
    figure.path(at(angles, reach), stroke="@blue", stroke_width=3)
    x, y = at(angles[beam], reach[beam])
    figure.add("circle", cx=float(x), cy=float(y), r=7, fill="@surface", stroke="@orange",
               stroke_width=3)  # fmt: skip
    for i, (color, words) in enumerate([
        ("@quiet", "measured"), ("@blue", "with wide edges"), ("@orange", "the aim"),
    ]):  # fmt: skip
        x = left + (0, 92, 226)[i]
        figure.add("rect", x=x, y=bottom + 38, width=12, height=12, rx=3, fill=color)
        figure.text(x + 17, bottom + 49, words, class_="small")
    figure.text(left + 4, top - 10, "meters", "@quiet", class_="small")
    figure.save("extended_edges")


FIGURES = (past_boxes, bubble_and_gap, wider_than_a_beam, extended_edges)
