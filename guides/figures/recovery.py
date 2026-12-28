"""The figures of the guide to recovery."""

from __future__ import annotations

import math

import numpy as np
from figure import Figure, arrow
from scene import CAR, HALF, View, along_the_line

from pyssarv.assist import Situation, hits
from pyssarv.assist.arcs import along
from pyssarv.assist.recovery.memory import Memory
from pyssarv.maps import Track
from pyssarv.messages import DriveCommand, Pose
from pyssarv.sim import Simulation

WALLS = np.array([[-1, -0.7], [5.4, -0.7], [5.4, 6], [4, 6], [4, 0.7], [-1, 0.7]])


def corner() -> Track:
    """A hall 1.4 m wide that turns left."""
    size = 0.05
    free = np.zeros((round(6.8 / size), round(6.6 / size)), dtype=bool)
    free[2:30, 2:130] = free[2:136, 102:130] = True
    turned = np.linspace(0, math.pi / 2, 20)
    middle = np.concatenate([
        np.stack([np.linspace(-1, 3.5, 60), np.zeros(60)], axis=1),
        np.stack([3.5 + 1.2 * np.sin(turned), 1.2 - 1.2 * np.cos(turned)], axis=1)[1:],
        np.stack([np.full(60, 4.7), np.linspace(1.2, 6, 60)], axis=1)[1:],
    ])  # fmt: skip
    return Track("corner", free, size, Pose(-1.1, -0.8, 0.0), centerline=middle)


def crash(seconds: float, **recovery) -> list[dict]:
    """Take the corner too late, and drive on as well as possible after the crash."""
    track = corner()
    sim = Simulation(track)
    sim.runtime.slots["recovery"].tune(**recovery)
    sim.runtime.advance(0.02)
    sim.place(Pose(1.0, 0.0, 0.0))
    memory, stood, seen = Memory(), False, []
    for _ in range(round(100 * seconds)):
        state = sim.state
        stood = stood or (state.contacts > 0 and abs(state.speed) < 0.05)
        asked = along_the_line(track, state.pose, 2.0) if stood else (
            DriveCommand(2.0, 0.3 if state.pose.x > 4.2 else 0.0)
        )  # fmt: skip
        sim.command(asked)
        sim.runtime.advance(0.01)
        scan, motion, sent = (sim.runtime.read(name).value
                              for name in ("scan", "odometry", "command"))  # fmt: skip
        now = Situation(hits(scan, CAR, motion, 0.0), motion, asked, sent.steering, CAR,
                        sim.runtime.now, sim.state.pose, track)  # fmt: skip
        memory.update(now)
        seen.append({"pose": sim.state.pose, "stood": stood, "now": now,
                     "hidden": memory.hidden(now, 2.0),
                     "acting": sim.runtime.read("recovery").value.acting})  # fmt: skip
    return seen


def crash_with_and_without() -> None:
    """The same crash with and without the assist."""
    figure = Figure(760, 372, "Two cars crash. The one with the assist backs up and drives on.")
    seconds, shown = 7.4, 6.2
    for column, (name, color, mode) in enumerate([
        ("Without the assist", "@orange", "off"), ("With the assist", "@blue", "on"),
    ]):  # fmt: skip
        seen = crash(shown, mode=mode)
        poses = [one["pose"] for one in seen]
        left = 24.0 + 362 * column
        view = View((left, 48.0, 350.0, 300.0), (3.6, 1.05), 84.0)
        view.path([pose[:2] for pose in poses], stroke=color, stroke_width=2, opacity=0.5)
        backing = [one["pose"][:2] for one in seen if one["acting"]]
        if backing:
            view.path(backing, stroke="@aqua", stroke_width=6, stroke_linecap="round")
        view.walls(WALLS)
        view.moving_car(figure, f"car{column}", seconds, [0.01 * i for i in range(0, len(seen), 7)],
                        poses[::7], color)  # fmt: skip
        view.show(figure)
        figure.text(left, 34, name, class_="strong")
        figure.text(
            left + 148 - 18 * column,
            34,
            "backs up on the green part" if column else "stays there",
            "@quiet",
        )
    figure.save("crash_with_and_without")


def behind_the_car() -> None:
    """What the LiDAR sees after a crash, and what the car remembers."""
    one = next(one for one in crash(4.0, mode="off") if one["stood"])
    pose, now, hidden = one["pose"], one["now"], one["hidden"]
    figure = Figure(760, 372, "The LiDAR does not see behind the car. The car remembers it.")
    view = View((24.0, 24.0, 500.0, 324.0), (4.05, 0.45), 128.0)
    lidar = np.array([CAR.lidar_forward, 0.0])
    edges = [lidar + 9.0 * np.array([math.cos(a), math.sin(a)]) for a in (2.356, 3.1416, -2.356)]
    view.path(pose.to_map(np.array([lidar, *edges])), closed=True, fill="@solid", opacity=0.55)
    for points, color in ((now.points[::3], "@wall"), (hidden, "@blue")):
        for point in pose.to_map(points):
            view.dot(point, r=2.4, fill=color)
    view.car(pose)
    view.dot(pose.to_map(lidar), r=4.5, fill="@text")
    view.show(figure)
    for row, (color, words) in enumerate([
        ("@wall", "Seen right now"), ("@solid", "Not seen: 90° behind the car"),
        ("@blue", "Remembered from before"),
    ]):  # fmt: skip
        figure.add("rect", x=520, y=150 + 30 * row, width=14, height=14, rx=3, fill=color)
        figure.text(542, 162 + 30 * row, words)
    figure.save("behind_the_car")


def reversing() -> None:
    """Which way the nose turns, forward and backward."""
    figure = Figure(760, 300, "Wheels to the left: forward the nose turns left, backward right")
    curve, gone = math.tan(CAR.max_steering) / CAR.wheelbase, 0.6
    for column, (name, way) in enumerate((("Forward", 1), ("Backward", -1))):
        left = 24.0 + 362 * column
        view = View((left, 56.0, 350.0, 224.0), (0.3 * way + 0.12, 0.06 + 0.02 * way), 190.0)
        steps = [along(curve, way * gone * i / 4) for i in range(5)]
        for i, pose in enumerate(steps):
            last = i == len(steps) - 1
            color = "@blue" if last else "@orange"
            view.car(pose, fill=color if i in (0, 4) else "none", stroke=color, stroke_width=1.5,
                     opacity=1 if i in (0, 4) else 0.5)  # fmt: skip
        for pose in (steps[0], steps[-1]):
            for side in (HALF - 0.03, 0.03 - HALF):
                axle = np.array([CAR.wheelbase, side])
                turned = 0.07 * np.array([math.cos(CAR.max_steering), math.sin(CAR.max_steering)])
                view.path(pose.to_map(np.array([axle - turned, axle + turned])), stroke="@text",
                          stroke_width=5)  # fmt: skip
        view.show(figure)
        turn = math.degrees(steps[-1].heading)
        side = "left" if turn > 0 else "right"
        figure.text(left, 32, name, class_="strong")
        figure.text(left + 90, 32, f"{gone:.1f} m: the nose turns {abs(turn):.0f}° to the {side}",
                    "@quiet")  # fmt: skip
    figure.save("reversing")


def ways_back() -> None:
    """The same crash, and where the car stands after backing up in each of the ways."""
    figure = Figure(760, 296, "After the same crash, each way ends facing another direction")
    says = {"gap": "faces the way out", "opposite": "turns on",
            "back": "is where it was", "straight": "keeps its heading"}  # fmt: skip
    for column, (turn, words) in enumerate(says.items()):
        seen = crash(4.5, mode="on", turn=turn)
        first = next(i for i, one in enumerate(seen) if one["acting"])
        last = next(i for i in range(first, len(seen)) if not seen[i]["acting"])
        start, end = seen[first]["pose"], seen[last]["pose"]
        left = 24.0 + 180 * column
        view = View((left, 68.0, 172.0, 208.0), (4.5, 0.55), 80.0)
        view.path([one["pose"][:2] for one in seen[:first]], stroke="@orange", stroke_width=2,
                  opacity=0.6)  # fmt: skip
        view.car(start, fill="none", stroke="@orange", stroke_width=2, stroke_dasharray="5 4")
        view.path([one["pose"][:2] for one in seen[first:last]], stroke="@aqua", stroke_width=6,
                  stroke_linecap="round")  # fmt: skip
        view.car(end, fill="@blue")
        view.walls(WALLS)
        ahead = end.to_map(np.array([[0.5, 0.0], [1.1, 0.0]]))
        arrow(view.parts, *view.place(ahead), "@blue")
        view.show(figure)
        figure.text(left, 34, turn, class_="strong")
        figure.text(left, 55, f"{words}, {math.degrees(end.heading):.0f}°", "@quiet")
    figure.save("ways_back")


FIGURES = (crash_with_and_without, behind_the_car, reversing, ways_back)
