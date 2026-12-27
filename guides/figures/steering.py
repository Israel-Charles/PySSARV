"""The figures of the guide to steering assistance."""

from __future__ import annotations

import math

import numpy as np
from figure import Figure
from scene import CAR, FRONT, HALF, REAR, View, hall, on_the_line

from pyssarv.assist import Situation, hits
from pyssarv.assist.arcs import along, free_distances, lane
from pyssarv.assist.steering import STEERING
from pyssarv.maps import Track, TrackOptions, generate
from pyssarv.messages import DriveCommand, Pose
from pyssarv.sim import Simulation

STRAIGHT_ON = DriveCommand(2.0, 0.0)


def curve_of(angle: float) -> float:
    return math.tan(angle) / CAR.wheelbase


def drive(track: Track, start: Pose, asked: DriveCommand, seconds: float, **steering) -> list[dict]:
    """Drive with the same command all the time. One entry per 20 ms."""
    sim = Simulation(track)
    sim.runtime.slots["steer_assist"].switch(steering.pop("method", "walls"))
    sim.runtime.slots["steer_assist"].tune(**steering)
    sim.runtime.advance(0.02)
    sim.place(start)
    seen = []
    for _ in range(round(50 * seconds)):
        sim.command(asked)
        sim.runtime.advance(0.02)
        seen.append({"pose": sim.state.pose, "contacts": sim.state.contacts,
                     "steers": sim.runtime.read("steer_assist").value.acting,
                     "steering": sim.runtime.read("command").value.steering})  # fmt: skip
    return seen


def bend_with_and_without() -> None:
    """The same bend with and without the assist, by a driver who never steers."""
    track = generate(TrackOptions(seed=5))
    start = on_the_line(track, 0.2)
    figure = Figure(760, 372, "Two cars in the same bend. The one with the assist gets around it.")
    seconds, shown = 6.6, 5.8
    for column, (name, color, mode) in enumerate([
        ("Without the assist", "@orange", "off"), ("With the assist", "@blue", "on"),
    ]):  # fmt: skip
        seen = drive(track, start, STRAIGHT_ON, shown, mode=mode)
        assert (seen[-1]["contacts"] > 0) == (mode == "off")
        left = 24.0 + 362 * column
        view = View((left, 48.0, 350.0, 300.0), track_middle(track), 44.0)
        view.track(track)
        poses = [one["pose"] for one in seen]
        way = np.array([pose[:2] for pose in poses])
        view.path(way, stroke=color, stroke_width=2, opacity=0.5)
        for i in range(0, len(seen) - 4, 4):
            if seen[i]["steers"] and mode == "on":
                view.path(way[i : i + 5], stroke=color, stroke_width=6, stroke_linecap="round")
        view.moving_car(figure, f"car{column}", seconds, [0.02 * i for i in range(0, len(seen), 4)],
                        poses[::4], color)  # fmt: skip
        view.show(figure)
        figure.text(left, 34, name, class_="strong")
        if mode == "off":
            hit = next(i for i, one in enumerate(seen) if one["contacts"])
            figure.animate("hit", seconds, [
                (0, "opacity: 0"), (0.02 * hit, "opacity: 0"), (0.02 * hit + 0.1, "opacity: 1"),
                (seconds, "opacity: 1")])  # fmt: skip
            figure.text(left + 150, 34, "hits the wall", "@quiet", class_="hit")
        else:
            figure.text(left + 130, 34, "thick where it steers", "@quiet")
    figure.save("bend_with_and_without")


def track_middle(track: Track) -> np.ndarray:
    seen = drive(track, on_the_line(track, 0.2), STRAIGHT_ON, 5.8, mode="on")
    way = np.array([one["pose"][:2] for one in seen])
    return (way.min(axis=0) + way.max(axis=0)) / 2


def circles() -> None:
    """The circles that the wheels and the floor allow."""
    figure = Figure(760, 286, "Circles by steering angle, and the tightest ones by speed")
    cornering = STEERING.create("walls").params.cornering
    by_wheels = [(f"{degrees}°", CAR.wheelbase / math.tan(math.radians(degrees)))
                 for degrees in (5, 10, 24)]  # fmt: skip
    by_floor = [(f"{speed} m/s", speed**2 / cornering) for speed in (5, 4, 3)]
    for column, (title, circles) in enumerate([
        ("By steering angle", by_wheels), ("The tightest the floor allows", by_floor),
    ]):  # fmt: skip
        left = 24.0 + 362 * column
        view = View((left, 44.0, 350.0, 226.0), (1.72, 0.95), 88.0)
        labels = []
        for name, radius in circles:
            turned = np.linspace(0, min(1.45, 3.4 / radius), 40)
            arc = np.stack([radius * np.sin(turned), radius * (1 - np.cos(turned))], axis=1)
            view.path(arc, stroke="@blue", stroke_width=3)
            labels.append((view.place(arc[-1])[0], f"{name}: {radius:.1f} m"))
        view.car(Pose(0.0, 0.0, 0.0))
        view.show(figure)
        figure.text(left, 32, title, class_="strong")
        for (x, y), words in labels:
            figure.text(float(x), float(y) - 9, words, text_anchor="middle")
    figure.save("circles")


def before_a_bend(back: int = 0) -> tuple[Situation, Pose, Track]:
    """What the car knows when the assist starts to steer, or some steps of 10 ms before."""
    track = generate(TrackOptions(seed=5))
    sim = Simulation(track)
    sim.runtime.slots["steer_assist"].tune(mode="on")
    sim.runtime.advance(0.02)
    sim.place(on_the_line(track, 0.2))
    seen = []
    while not seen or not sim.runtime.read("steer_assist").value.acting:
        sim.command(STRAIGHT_ON)
        sim.runtime.advance(0.01)
        scan, motion = (sim.runtime.read(name).value for name in ("scan", "odometry"))
        points = hits(scan, CAR, motion, 0.0)
        seen.append((Situation(points, motion, STRAIGHT_ON, 0.0, CAR), sim.state.pose))
    return *seen[-1 - back], track


def fan() -> None:
    """Every steering angle, and how far it leads."""
    now, pose, track = before_a_bend()
    whole, side = 1.3, HALF + STEERING.create("walls").params.distance
    angles = np.linspace(-CAR.max_steering, CAR.max_steering, 21)
    rooms = free_distances(now.points, np.tan(angles) / CAR.wheelbase, FRONT, REAR, side, side)[0]
    free = rooms >= whole
    best = int(np.where(free, np.abs(angles), math.inf).argmin())
    figure = Figure(760, 372, "The steering angles that are free, and those that end at a wall")
    view = View((24.0, 24.0, 470.0, 324.0), pose.to_map((0.72, -0.45)), 158.0, pose.heading)
    view.track(track)
    view.path(pose.to_map(lane(curve_of(angles[best]), FRONT, whole, HALF)), closed=True,
              fill="@clear")  # fmt: skip
    for i, (angle, room) in enumerate(zip(angles, rooms, strict=True)):
        length = min(room, whole)
        if length < 0.01:
            continue
        way = pose.to_map(lane(curve_of(angle), FRONT, length, 0.0)[:17])
        color = "@blue" if free[i] else "@danger"
        view.path(way, stroke=color, stroke_width=4 if i == best else 1.5)
        if not free[i]:
            view.dot(way[-1], r=3.5, fill=color)
    view.car(pose)
    view.show(figure)
    for row, (color, words) in enumerate([
        ("@danger", f"{(~free).sum()} angles end at a wall"),
        ("@blue", f"{free.sum()} are free for {whole:.1f} m"),
        ("@clear", f"{math.degrees(abs(angles[best])):.0f}° is the smallest change"),
    ]):  # fmt: skip
        figure.add("rect", x=520, y=150 + 30 * row, width=14, height=14, rx=3, fill=color)
        figure.text(542, 162 + 30 * row, words)
    figure.save("fan")


def two_moves() -> None:
    """Going on as the driver steers for a moment, and what is left then."""
    first, then = 0.4, 1.0  # 0.2 s and 0.5 s at 2 m/s
    side = HALF + STEERING.create("walls").params.distance
    curves = np.tan(np.linspace(-CAR.max_steering, CAR.max_steering, 11)) / CAR.wheelbase
    figure = Figure(760, 372, "Two moments before a bend. In the second, it is time to steer.")
    for column, back in enumerate((14, 0)):
        now, pose, track = before_a_bend(back)
        left = 24.0 + 362 * column
        view = View((left, 72.0, 350.0, 276.0), pose.to_map((0.8, -0.42)), 128.0, pose.heading)
        view.track(track)
        there = along(0.0, first)
        points = there.from_map(now.points)
        rooms = free_distances(points, curves, FRONT, REAR, side, side)[0]
        ok = rooms >= then
        view.path(pose.to_map(lane(0.0, FRONT, first, HALF)), closed=True, fill="@clear")
        for curve, room, free in zip(curves, rooms, ok, strict=True):
            if room > 0.01:
                way = there.to_map(lane(curve, FRONT, min(room, then), 0.0)[:17])
                view.path(pose.to_map(way), stroke="@blue" if free else "@danger",
                          stroke_width=3.5 if free else 1.5)  # fmt: skip
                if not free:
                    view.dot(pose.to_map(way[-1]), r=3.5, fill="@danger")
        view.path(pose.to_map(there.to_map(CAR.corners())), closed=True, stroke="@orange",
                  stroke_width=2, stroke_dasharray="5 4")  # fmt: skip
        view.car(pose)
        view.show(figure)
        title = "Leave the driver alone" if ok.any() else "Steer now"
        says = f"{ok.sum()} ways out from the dashed place" if ok.any() else "no way out from there"
        figure.text(left, 34, title, class_="strong")
        figure.text(left, 56, says, "@quiet")
        assert ok.any() == (column == 0)
    figure.save("two_moves")


def pure_pursuit() -> None:
    """Aiming at a point on a line."""
    figure = Figure(760, 296, "The car aims at a point on the line, and the arc that leads there")
    view = View((24.0, 20.0, 712.0, 256.0), (0.86, 0.17), 330.0)
    x = np.linspace(-0.3, 2.2, 60)
    line = np.stack([x, 0.42 - 0.06 * (x - 0.3) ** 2], axis=1)
    target = line[np.abs(np.hypot(*line.T) - 1.0 - (x < 0)).argmin()]
    ahead, beside = map(float, target)
    curve = 2 * beside / (ahead**2 + beside**2)
    way = lane(curve, 0.0, math.asin(ahead * curve) / curve, 0.0)[:17]
    view.path(line, stroke="@clear", stroke_width=14)
    view.path([[0, 0], [ahead, 0]], stroke="@quiet", stroke_width=1.5, stroke_dasharray="5 4")
    view.path([[ahead, 0], target], stroke="@danger", stroke_width=3)
    view.path([[0, 0], target], stroke="@quiet", stroke_width=2)
    view.car(Pose(0.0, 0.0, 0.0), opacity=0.85)
    view.path(way, stroke="@blue", stroke_width=4)
    view.dot((0, 0), r=5, fill="@text")
    view.dot(target, r=9, fill="none", stroke="@danger", stroke_width=3)
    view.show(figure)

    def label(at, words: str, color: str = "@text", **more) -> None:
        figure.text(*map(float, view.place(at)[0]), words, color, **more)

    angle = math.degrees(math.atan(CAR.wheelbase * curve))
    label((1.25, 0.47), "The line")
    label((ahead + 0.03, beside / 2 - 0.02), f"y = {beside:.2f} m")
    label((0.4, 0.21), f"d = {math.hypot(ahead, beside):.1f} m", text_anchor="end")
    label((0.5, -0.07), "Blue: the arc that ends there", "@quiet", class_="small")
    label((1.92, -0.07), f"δ = atan(2 · {CAR.wheelbase} · {beside:.2f} / 1.0²) = {angle:.0f}°",
          text_anchor="end", class_="strong")  # fmt: skip
    figure.save("pure_pursuit")


def steering_settings() -> None:
    """The same drive with other settings, one at a time."""
    place = Pose(2.0, 0.0, 0.0)
    track, line = hall(30.0, 3.0), generate(TrackOptions(seed=3, width=2.5))
    rows = np.arange(0, len(line.centerline), 0.05)
    middle = np.stack([np.interp(rows, np.arange(len(line.centerline)), values)
                       for values in line.centerline[:, :2].T], axis=1)  # fmt: skip
    into = DriveCommand(2.0, 0.1)

    def to_wall(pose: Pose) -> float:
        return 1.5 - float(pose.to_map(CAR.corners())[:, 1].max())

    def to_line(pose: Pose) -> float:
        return float(np.hypot(*(middle - pose[:2]).T).min())

    panels = [
        ("walls: distance", "how close to a wall", (0.05, 0.15, 0.3), track, place, to_wall),
        ("line: distance", "how far from the line", (0.0, 0.2, 0.5), line, line.start, to_line),
    ]
    figure = Figure(760, 330, "The distance to a wall and to a line, for three settings of each")
    top, bottom, wide, seconds, most = 110.0, 262.0, 290.0, 5.0, 1.0
    for column, (name, about, values, where, start, measure) in enumerate(panels):
        left = 60.0 + 362 * column
        figure.text(left, 34, name, class_="strong")
        figure.text(left + 130, 34, about, "@quiet")
        for meters in (0.0, 0.5, 1.0):
            y = bottom - meters / most * (bottom - top)
            figure.add("line", x1=left, x2=left + wide, y1=y, y2=y,
                       stroke="@wall" if not meters and not column else "@line",
                       stroke_width=6 if not meters and not column else 1)  # fmt: skip
            figure.text(left - 10, y + 5, f"{meters:g}", "@quiet", text_anchor="end",
                        class_="small")  # fmt: skip
        for second in range(6):
            figure.text(left + second / seconds * wide, bottom + 22, str(second), "@quiet",
                        text_anchor="middle", class_="small")  # fmt: skip
        for i, (value, color) in enumerate(zip(values, ("@orange", "@blue", "@aqua"),
                                               strict=True)):  # fmt: skip
            seen = drive(where, start, into, seconds, mode="on", distance=value,
                         method="line" if column else "walls")  # fmt: skip
            points = [(left + 0.02 * i / seconds * wide,
                       bottom - min(measure(one["pose"]), most) / most * (bottom - top))
                      for i, one in enumerate(seen)]  # fmt: skip
            figure.path(np.array(points), stroke=color, stroke_width=2.5)
            figure.add("rect", x=left + 80 * i, y=56, width=12, height=12, rx=3, fill=color)
            figure.text(left + 80 * i + 17, 67, f"{value:g} m", class_="small")
    figure.text(380, bottom + 48, "Seconds. Up: meters", "@quiet", text_anchor="middle",
                class_="small")  # fmt: skip
    figure.save("steering_settings")


FIGURES = (
    bend_with_and_without, circles, fan, two_moves, pure_pursuit, steering_settings,
)  # fmt: skip
