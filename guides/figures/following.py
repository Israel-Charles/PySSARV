"""The figures of the guide to wall following."""

from __future__ import annotations

import math

import numpy as np
from figure import Figure
from scene import CAR, HALF, View, hall

from pyssarv.assist import hits
from pyssarv.driver import View as Seen
from pyssarv.driver.follow_wall import FollowWall, _first_of_left_wall
from pyssarv.driver.follow_wall_pid import FollowWallPid
from pyssarv.maps import Track, TrackOptions, generate
from pyssarv.messages import Pose
from pyssarv.sim import Simulation

LIDAR = np.array([CAR.lidar_forward, 0.0])


def beside(point: np.ndarray, x: float, y: float) -> np.ndarray:
    return point + np.array([x, y])


def drive(track: Track, start: Pose, seconds: float, method: str = "follow_wall",
          **settings) -> list[dict]:  # fmt: skip
    """Let a driver drive. One entry per 20 ms."""
    sim = Simulation(track)
    sim.runtime.slots["driver"].switch(method)
    sim.runtime.slots["driver"].tune(mode="on", **settings)
    sim.runtime.advance(0.02)
    sim.place(start)
    seen = []
    for _ in range(round(50 * seconds)):
        sim.runtime.advance(0.02)
        seen.append({"pose": sim.state.pose, "contacts": sim.state.contacts,
                     "steering": sim.state.steering, "view": view_of(sim)})  # fmt: skip
    return seen


def view_of(sim: Simulation) -> Seen:
    """What the driver of a simulation knows now."""
    scan, motion = (sim.runtime.read(name).value for name in ("scan", "odometry"))
    return Seen(scan, hits(scan, CAR, motion, 0.0), motion, CAR, sim.runtime.now)


def four_sides() -> None:
    """A lap with each setting of `side`."""
    track = generate(TrackOptions(seed=3, length=30.0, width=2.0))
    line = track.centerline[:, :2]
    middle, size = (line.min(axis=0) + line.max(axis=0)) / 2, np.ptp(line, axis=0) + 2.4
    figure = Figure(
        760, 476, "A lap along the left wall, the right wall, the middle, and the inside"
    )
    seconds = 11.6
    for i, side in enumerate(("left", "right", "middle", "inside")):
        left, top = 24.0 + 362 * (i % 2), 48.0 + 226 * (i // 2)
        seen = drive(track, track.start, seconds, side=side, speed=3.0, distance=0.3)
        assert seen[-1]["contacts"] == 0
        view = View((left, top, 350.0, 180.0), middle, float(min((350.0, 180.0) / size)))
        view.track(track)
        poses = [one["pose"] for one in seen]
        view.path([pose[:2] for pose in poses[::4]], stroke="@blue", stroke_width=2.5)
        view.moving_car(figure, f"side{i}", seconds, [0.02 * k for k in range(0, len(seen), 6)],
                        poses[::6], "@orange")  # fmt: skip
        view.show(figure)
        figure.text(left, top - 12, side, class_="strong")
    figure.save("four_sides")


def two_beams() -> None:
    """Two distances give the angle to the wall and the distance to it."""
    figure = Figure(760, 306, "Two beams to the wall, and the distance and angle they give")
    pose, wall = Pose(0.0, 0.0, math.radians(-15)), 1.0
    lidar = pose.to_map(LIDAR[None])[0]
    away, between, reach = -pose.heading, math.radians(FollowWallPid.Params().beams), 0.7
    # The hall's left wall is `wall` meters from the LiDAR.
    sim = Simulation(hall(12.0, 2 * (wall + 1.0)))
    sim.runtime.advance(0.02)
    sim.place(Pose(4.0, 1.0 + lidar[1] * -1, pose.heading))
    sim.runtime.advance(0.05)
    left = FollowWallPid().look(view_of(sim), reach)[0]
    assert abs(left.now + HALF - wall) < 0.02
    assert abs(left.ahead - left.now - reach * math.sin(away)) < 0.02
    view = View((24.0, 14.0, 712.0, 284.0), beside(lidar, 0.84, 0.38), 205.0)
    top = float(lidar[1]) + wall
    view.path([[-1.5, top], [4.0, top]], stroke="@wall", stroke_width=6)
    ends = {}
    for name, angle in (("b", math.pi / 2), ("a", math.pi / 2 - between)):
        way = pose.heading + angle
        ends[name] = lidar + wall / math.sin(way) * np.array([math.cos(way), math.sin(way)])
        view.path([lidar, ends[name]], stroke="@blue", stroke_width=3)
        view.dot(ends[name], r=5, fill="@blue")
    foot = np.array([lidar[0], top])
    view.path([lidar, foot], stroke="@danger", stroke_width=3)
    place = pose.to_map((beside(LIDAR, reach, 0.0))[None])[0]
    view.path([lidar, beside(lidar, 1.0, 0.0)], stroke="@quiet", stroke_width=1.5,
              stroke_dasharray="5 4")  # fmt: skip
    view.path([lidar, place], stroke="@orange", stroke_width=2.5)
    view.path([place, [place[0], top]], stroke="@danger", stroke_width=3, stroke_dasharray="7 5")
    view.car(pose, opacity=0.85)
    view.dot(lidar, r=5, fill="@text")
    view.dot(place, r=8, fill="@surface", stroke="@orange", stroke_width=3)
    view.show(figure)

    def label(at, words: str, color: str = "@text", **more) -> None:
        figure.text(*map(float, view.place(at)[0]), words, color, **more)

    b, a = (math.dist(lidar, ends[name]) for name in "ba")
    label(beside(lidar, 0.17, 0.45), f"b = {b:.2f} m")
    label(beside(lidar, 1.16, 0.46), f"a = {a:.2f} m")
    label(beside(lidar, -0.05, 0.62), f"D = {wall:.2f} m", text_anchor="end")
    label(beside(place, 0.06, 0.34), f"D ahead = {wall + reach * math.sin(away):.2f} m")
    label(beside(lidar, 1.05, -0.03), f"α = {math.degrees(away):.0f}°")  # noqa: RUF001
    label(beside(place, 0.1, -0.05), "the place ahead", "@quiet")
    label(beside((lidar + place) / 2, -0.02, -0.14), f"L = {reach} m", text_anchor="middle")
    label((lidar[0] + 2.25, top - 0.12), "The wall", "@quiet")
    figure.save("two_beams")


def before_a_bend() -> tuple[Seen, Pose, Track]:
    track = generate(TrackOptions(seed=3, length=30.0, width=2.0))
    seen = drive(track, track.start, 9.0, side="middle", speed=2.0)
    one = min(seen, key=lambda one: abs(one["pose"].x - 3.1) + 9 * (one["pose"].y > 4.5))
    return one["view"], one["pose"], track


def opening() -> None:
    """The two walls in a scan, from above and by angle."""
    now, pose, track = before_a_bend()
    first = _first_of_left_wall(now.points - LIDAR, "middle")
    figure = Figure(760, 372, "The two walls in a scan meet where the distance jumps")
    view = View((24.0, 48.0, 350.0, 300.0), pose.to_map(((1.95, -1.35),))[0], 58.0, pose.heading)
    view.track(track)
    points = pose.to_map(now.points)
    for part, color in ((points[:first], "@aqua"), (points[first:], "@blue")):
        for point in part[::6]:
            view.dot(point, r=3, fill=color)
    view.path(points[first - 1 : first + 1], stroke="@danger", stroke_width=3,
              stroke_dasharray="6 4")  # fmt: skip
    view.car(pose)
    view.show(figure)
    figure.text(24, 34, "From above", class_="strong")

    left, right, top, bottom, most = 420.0, 736.0, 62.0, 300.0, 6.0
    away = np.hypot(*(now.points - LIDAR).T)
    angles = np.degrees(np.arctan2(*(now.points - LIDAR).T[::-1]))
    figure.text(left, 34, "The same scan, beam by beam", class_="strong")

    def at(angle, meters) -> np.ndarray:
        across = left + (135 - np.asarray(angle)) / 270 * (right - left)
        return np.stack([across, bottom - np.minimum(meters, most) / most * (bottom - top)], -1)

    for meters in (0, 2, 4, 6):
        figure.path(np.stack([at(-135, meters), at(135, meters)]), stroke="@line")
        figure.text(left - 10, float(at(0, meters)[1]) + 5, str(meters), "@quiet",
                    text_anchor="end", class_="small")  # fmt: skip
    for angle, words in ((-90, "right"), (0, "ahead"), (90, "left")):
        figure.text(float(at(angle, 0)[0]), bottom + 22, words, "@quiet", text_anchor="middle",
                    class_="small")  # fmt: skip
    for part, color in ((slice(None, first), "@aqua"), (slice(first, None), "@blue")):
        figure.path(at(angles[part], away[part]), stroke=color, stroke_width=3)
    figure.path(at(angles[first - 1 : first + 1], away[first - 1 : first + 1]), stroke="@danger",
                stroke_width=3, stroke_dasharray="6 4")  # fmt: skip
    for i, (color, words) in enumerate([
        ("@blue", "left wall"), ("@danger", "opening"), ("@aqua", "right wall"),
    ]):  # fmt: skip
        figure.add("rect", x=left + 105 * i, y=bottom + 38, width=12, height=12, rx=3, fill=color)
        figure.text(left + 17 + 105 * i, bottom + 49, words, class_="small")
    figure.text(left + 4, top - 10, "meters", "@quiet", class_="small")
    figure.save("opening")


def square_corner() -> None:
    """A corner that turns away from the followed wall, seen by both methods."""
    pose = Pose(-0.65, 0.35, 0.0)
    outline = np.array([[-5, 1], [1, 1], [1, -5]]), np.array([[-5, -1], [-1, -1], [-1, -5]])
    free = np.ones((240, 240), dtype=bool)  # 12 m, with 0 in the middle
    free[140:, :] = free[:, 140:] = free[:100, :100] = False
    track = Track("corner", free, 0.05, Pose(-6.0, -6.0, 0.0))
    sim = Simulation(track)
    sim.runtime.advance(0.02)
    sim.place(pose)
    sim.runtime.advance(0.05)
    now, reach = view_of(sim), 0.9
    figure = Figure(760, 372, "In a corner. Two beams see a straight wall, the scan the corner")
    for column, (driver, title, says) in enumerate([
        (FollowWallPid(), "Two beams", "The wall on the left is straight. Go on!"),
        (FollowWall(), "The whole scan", "The left wall is also ahead. Turn right!"),
    ]):  # fmt: skip
        left, _, _, shapes = driver.look(now, reach)
        turns = left.ahead - left.now < -0.1
        assert turns == bool(column)
        box = 24.0 + 362 * column
        view = View((box, 72.0, 350.0, 276.0), (-0.6, -0.3), 100.0)
        view.path(np.concatenate([outline[0], outline[1][::-1]]), closed=True, fill="@surface")
        for wall in outline:
            view.walls(wall)
        for shape in shapes:
            if shape.kind == "dots":
                for point in pose.to_map(shape.points)[::8]:
                    view.dot(point, r=3.5, fill="@blue")
            else:
                view.path(pose.to_map(shape.points), stroke="@danger" if column else "@blue",
                          stroke_width=3)  # fmt: skip
        view.car(pose)
        view.dot(pose.to_map((beside(LIDAR, reach, 0.0))[None])[0], r=8, fill="@surface",
                 stroke="@orange", stroke_width=3)  # fmt: skip
        view.show(figure)
        figure.text(box, 34, title, class_="strong")
        figure.text(box, 56, says, "@quiet")
    figure.save("square_corner")


def following_settings() -> None:
    """The way to a wall with other settings, one at a time."""
    track, start, speed, seconds = hall(40.0, 4.0), Pose(2.0, 0.6, 0.0), 4.0, 5.0
    panels = [("look_ahead", "how far ahead it looks", (0.0, 0.35, 1.0), "s"),
              ("kp", "how hard it steers", (0.3, 1.0, 4.0), "")]  # fmt: skip
    figure = Figure(760, 330, "The room to the wall over time, for three settings of each")
    top, bottom, wide, most = 110.0, 262.0, 290.0, 1.5
    for column, (name, about, values, unit) in enumerate(panels):
        left = 60.0 + 362 * column
        figure.text(left, 34, name, class_="strong")
        figure.text(left + 110, 34, about, "@quiet")
        for meters in (0.0, 0.5, 1.0, 1.5):
            y = bottom - meters / most * (bottom - top)
            figure.add("line", x1=left, x2=left + wide, y1=y, y2=y,
                       stroke="@line" if meters else "@wall",
                       stroke_width=1 if meters else 6)  # fmt: skip
            figure.text(left - 10, y + 5, f"{meters:g}", "@quiet", text_anchor="end",
                        class_="small")  # fmt: skip
        for second in range(6):
            figure.text(left + second / seconds * wide, bottom + 22, str(second), "@quiet",
                        text_anchor="middle", class_="small")  # fmt: skip
        for i, (value, color) in enumerate(zip(values, ("@orange", "@blue", "@aqua"), strict=True)):
            seen = drive(track, start, seconds, "follow_wall_pid", speed=speed, **{name: value})
            rooms = [2.0 - float(one["pose"].to_map(CAR.corners())[:, 1].max()) for one in seen]
            points = [(left + 0.02 * i / seconds * wide, bottom - room / most * (bottom - top))
                      for i, room in enumerate(rooms)]  # fmt: skip
            figure.path(np.array(points), stroke=color, stroke_width=2.5)
            figure.add("rect", x=left + 80 * i, y=56, width=12, height=12, rx=3, fill=color)
            figure.text(left + 80 * i + 17, 67, f"{value:g} {unit}", class_="small")
    figure.text(380, bottom + 48, "Seconds. Up: meters from the wall", "@quiet",
                text_anchor="middle", class_="small")  # fmt: skip
    figure.save("following_settings")


FIGURES = (four_sides, two_beams, opening, square_corner, following_settings)
