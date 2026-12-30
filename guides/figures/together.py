"""The figure of the page about all assists together."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from figure import Figure
from scene import CAR, View

from pyssarv.assist import hits
from pyssarv.maps import MapFolder
from pyssarv.messages import DriveCommand, Pose
from pyssarv.sim import Simulation

MAPS = Path(__file__).parents[2] / "maps"


def a_lap() -> None:
    """A lap of ICRA 2025 with the throttle held and no steering, and who helped where."""
    sim = Simulation(MapFolder(MAPS).load("ICRA_2025"))
    for name in ("steer_assist", "brake_assist", "recovery"):
        sim.runtime.slots[name].tune(mode="on")
    sim.hold(False)
    sim.runtime.advance(0.05)
    start, driven, seen, walls = sim.state.pose, 0.0, [], []
    while driven < 50 or math.dist(sim.state.pose[:2], start[:2]) > 0.6:
        sim.command(DriveCommand(3.0, 0.0))
        sim.runtime.advance(0.02)
        driven += abs(sim.state.speed) * 0.02
        seen.append((sim.state.pose[:2], sim.runtime.read("control").value.helping))
        if len(seen) % 10 == 0:
            scan, motion = (sim.runtime.read(name).value for name in ("scan", "odometry"))
            points = hits(scan, CAR, motion, 0.0)
            near = points[np.hypot(*points.T) < 3.0]
            walls.append(sim.state.pose.to_map(near))
    touches = sim.state.contacts
    assert touches < 4

    way = np.array([place for place, _ in seen])
    lying = Pose(0.0, 0.0, math.radians(62))  # the long side of the track
    walls = np.round(lying.from_map(np.concatenate(walls)) / 0.12).astype(int)
    walls = np.unique(walls, axis=0) * 0.12
    low, high = walls.min(axis=0), walls.max(axis=0)
    scale = 700 / (high - low)[0]
    height = (high - low)[1] * scale
    figure = Figure(760, round(height + 104), "A lap without steering, and which assist helped")
    view = View((24.0, 74.0, 712.0, height + 12), lying.to_map((low + high) / 2), scale,
                lying.heading + math.pi / 2)  # fmt: skip
    dots = "".join(f"M{x:.1f},{y:.1f}h0" for x, y in view.place(lying.to_map(walls)))
    view.parts.add("path", d=dots, stroke="@wall", stroke_width=2.4, stroke_linecap="round")
    view.path(way[::4], stroke="@quiet", stroke_width=2)
    looks = [("steer_assist", "Steering", "@blue", 9, 0.45),
             ("brake_assist", "Braking", "@danger", 3, 1.0),
             ("recovery", "Backing up", "@aqua", 7, 1.0)]  # fmt: skip
    for name, _, color, wide, opacity in looks:
        acting = np.array([name in helping for _, helping in seen])
        edges = np.flatnonzero(np.diff(acting.astype(int), prepend=0, append=0))
        for first, last in edges.reshape(-1, 2):
            rows = [*range(max(first - 1, 0), last, 4), min(last, len(way) - 1)]
            view.path(way[rows], stroke=color, stroke_width=wide,
                      stroke_linecap="round", stroke_linejoin="round", opacity=opacity)  # fmt: skip
    view.dot(start[:2], r=6, fill="@orange", stroke="@surface", stroke_width=2)
    view.show(figure)
    figure.text(24, 34, f"One lap in {0.02 * len(seen):.0f} s without steering, with {touches} "
                f"light touch{'es' * (touches != 1)} of a wall", class_="strong")  # fmt: skip
    x = 24.0
    for name, label, color, _, opacity in looks:
        seconds = 0.02 * sum(name in helping for _, helping in seen)
        figure.add("rect", x=x, y=50, width=14, height=14, rx=3, fill=color, opacity=opacity)
        figure.text(x + 21, 62, f"{label}, {seconds:.0f} s")
        x += 150
    figure.add("rect", x=x, y=56, width=14, height=3, fill="@quiet")
    figure.text(x + 21, 62, "Nobody helps")
    figure.add("circle", cx=x + 144, cy=57, r=6, fill="@orange")
    figure.text(x + 157, 62, "Start")
    figure.save("a_lap")


FIGURES = (a_lap,)
