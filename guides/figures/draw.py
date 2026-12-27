"""Draws the figures of the guides, with the numbers taken from PySSARV itself.

    python guides/figures/draw.py

Each figure becomes two SVG files next to this script, one for light pages and one for dark ones.
"""

from __future__ import annotations

import math
from html import escape
from pathlib import Path

import numpy as np

from pyssarv.assist import Situation, hits
from pyssarv.assist.arcs import free_distances, lane
from pyssarv.assist.braking import BRAKING
from pyssarv.car_specs import CarSpecs
from pyssarv.control import merge
from pyssarv.maps import Track, TrackOptions, generate
from pyssarv.messages import Advice, DriveCommand, Odometry, Pose
from pyssarv.sim import Simulation

HERE = Path(__file__).parent
CAR = CarSpecs()
FRONT, REAR, HALF = CAR.corners()[0, 0], CAR.corners()[1, 0], CAR.width / 2
THEMES = {
    "light": {
        "surface": "#ffffff", "text": "#191919", "quiet": "#5f6368", "line": "#dddfe2",
        "wall": "#4b5057", "solid": "#d6d9dd", "blue": "#257de0", "orange": "#f47230",
        "aqua": "#00b894", "danger": "#dc3c3d", "clear": "rgb(37 125 224 / 0.22)",
        "blocked": "rgb(220 60 61 / 0.4)",
    },
    "dark": {
        "surface": "#191919", "text": "#efefef", "quiet": "#a2a6ab", "line": "#37393c",
        "wall": "#a7adb5", "solid": "#37393c", "blue": "#338ced", "orange": "#e76624",
        "aqua": "#00a888", "danger": "#eb6263", "clear": "rgb(51 140 237 / 0.32)",
        "blocked": "rgb(220 60 61 / 0.5)",
    },
}  # fmt: skip


class Figure:
    """An SVG drawing. A color is a name from a theme, written as `@name`."""

    def __init__(self, width: float, height: float, about: str) -> None:
        self.size, self.about = (width, height), about
        self.parts: list[str] = []
        self.rules: list[str] = []

    def add(self, tag: str, inside: str = "", **attributes) -> None:
        self.parts.append(element(tag, inside, **attributes))

    def text(self, x: float, y: float, words: str, color: str = "@text", **attributes) -> None:
        self.add("text", escape(words), x=x, y=y, fill=color, **attributes)

    def path(self, points: np.ndarray, closed: bool = False, **attributes) -> None:
        ends = " ".join(f"{x:.1f},{y:.1f}" for x, y in points)
        attributes = {"fill": "none"} | attributes
        self.add("polygon" if closed else "polyline", points=ends, **attributes)

    def animate(self, name: str, seconds: float, steps: list[tuple[float, str]]) -> None:
        """Rules by time for everything with the class `name`, repeated for ever."""
        frames = " ".join(f"{100 * at / seconds:.2f}% {{ {rule} }}" for at, rule in steps)
        self.rules.append(f"@keyframes {name} {{ {frames} }}")
        self.rules.append(f".{name} {{ animation: {name} {seconds}s linear infinite; }}")

    def save(self, name: str) -> None:
        width, height = self.size
        rules = [
            "text { font: 15px system-ui, sans-serif; }",
            ".small { font-size: 13px; } .strong { font-weight: 600; }",
            *self.rules,
            "@media (prefers-reduced-motion: reduce) { * { animation: none !important; } }",
        ]
        body = [
            element("title", escape(self.about)),
            element("style", "\n".join(rules)),
            element("rect", x=0.5, y=0.5, width=width - 1, height=height - 1, rx=8,
                    fill="@surface", stroke="@line"),
            *self.parts,
        ]  # fmt: skip
        attributes = {"xmlns": "http://www.w3.org/2000/svg", "viewBox": f"0 0 {width} {height}"}
        drawing = element("svg", "\n".join(body), role="img", **attributes)
        for theme, colors in THEMES.items():
            done = drawing
            for color, value in colors.items():
                done = done.replace(f"@{color}", value)
            (HERE / f"{name}.{theme}.svg").write_text(done + "\n", encoding="utf-8")


def element(tag: str, inside: str = "", **attributes) -> str:
    pairs = []
    for key, value in attributes.items():
        value = f"{value:.1f}".removesuffix(".0") if isinstance(value, float) else value
        pairs.append(f' {key.rstrip("_").replace("_", "-")}="{value}"')
    return f"<{tag}{''.join(pairs)}>{inside}</{tag}>"


def arrow(figure: Figure, start, end, color: str) -> None:
    start, end = np.array(start, float), np.array(end, float)
    along = (end - start) / np.hypot(*(end - start))
    across = np.array([-along[1], along[0]])
    figure.path(np.stack([start, end - 8 * along]), stroke=color, stroke_width=2.5)
    head = np.stack([end, end - 11 * along + 5 * across, end - 11 * along - 5 * across])
    figure.path(head, closed=True, fill=color)


def hall(length: float, width: float) -> Track:
    """A straight hall. It ends at x = `length`, and its middle is at y = 0."""
    free = np.zeros((round(width / 0.05) + 2, round(length / 0.05) + 2), dtype=bool)
    free[1:-1, 1:-1] = True
    return Track("hall", free, 0.05, Pose(-0.05, -width / 2 - 0.05, 0.0))


def toward_a_wall(speed: float, start: float, seconds: float, **settings) -> list[dict]:
    """Drive straight at a wall at x = 40 with the throttle held. One entry per 10 ms."""
    sim = Simulation(hall(40.0, 5.0))
    braking = sim.runtime.slots["brake_assist"]
    braking.tune(**settings)
    sim.runtime.advance(0.02)
    sim.place(Pose(20.0, 0.0, 0.0))
    seen = []
    while len(seen) < 100 * seconds:
        sim.command(DriveCommand(speed, 0.0))
        sim.runtime.advance(0.01)
        state = sim.state
        if state.pose.x >= start:
            advice = sim.runtime.read("brake_assist").value
            needed = braking.current.stopping_distance(state.speed, CAR)
            seen.append({"x": state.pose.x, "speed": state.speed, "needed": needed,
                         "braking": advice.acting and advice.doing == "braking",
                         "contacts": state.contacts})  # fmt: skip
    return seen


def with_and_without() -> None:
    """The same drive at a wall, with and without the assist."""
    wall, start, slower = 40.0, 34.8, 2.0  # shown at half speed
    figure = Figure(760, 372, "Two cars drive at a wall. The one with braking assist stops.")
    left, scale = 24.0, 128.0
    pixel = lambda x: left + (x - start - REAR) * scale  # noqa: E731
    runs = [
        ("Without the assist", "@orange", toward_a_wall(3.0, start, 2.3, mode="off"), 48.0),
        ("With the assist", "@blue", toward_a_wall(3.0, start, 2.3, mode="on"), 146.0),
    ]
    seconds = 2.3 * slower + 0.6
    chart_top, chart_bottom = 262.0, 334.0
    level = lambda speed: chart_bottom - speed / 3.0 * (chart_bottom - chart_top)  # noqa: E731
    for speed in (0, 1, 2, 3):
        figure.add("line", x1=left, x2=pixel(wall), y1=level(speed), y2=level(speed),
                   stroke="@line")  # fmt: skip
        figure.text(pixel(wall) + 8, level(speed) + 4, str(speed), "@quiet", class_="small")
    figure.text(
        left,
        chart_top - 12,
        "Speed in m/s, by where the front of the car is",
        "@quiet",
        class_="small",
    )

    for row, (name, color, seen, top) in enumerate(runs):
        middle = top + 32
        figure.text(left, top - 9, name, class_="strong")
        figure.add("rect", x=left, y=top, width=pixel(wall) - left, height=64, fill="@line",
                   opacity=0.35)  # fmt: skip
        figure.add("rect", x=pixel(wall), y=top, width=14, height=64, fill="@wall")
        shown = seen[::4]
        moves = [(slower * i * 0.04, one) for i, one in enumerate(shown)]
        moves.append((seconds, shown[-1]))
        x = [pixel(one["x"]) for _, one in moves]
        bumper = FRONT * scale
        speeds = [(at, f"transform: translate({px + bumper:.1f}px, {level(one['speed']):.1f}px)")
                  for (at, one), px in zip(moves, x, strict=True)]  # fmt: skip
        figure.animate(f"car{row}", seconds, [
            (at, f"transform: translate({px:.1f}px, {middle}px)")
            for (at, _), px in zip(moves, x, strict=True)
        ])  # fmt: skip
        figure.animate(f"dot{row}", seconds, speeds)
        ahead = ""
        if row:
            lengths = []
            for at, one in moves:
                room = min(one["needed"], wall - one["x"] - FRONT)
                look = "@blocked" if one["braking"] else "@clear"
                lengths.append((at, f"transform: scaleX({room * scale:.1f}); fill: {look}"))
            figure.animate("ahead", seconds, lengths)
            ahead = element("g", element(
                "rect", class_="ahead", width=1, height=HALF * 2 * scale, fill="@blocked",
                style=lengths[-1][1]), transform=f"translate({FRONT * scale:.1f} "
                f"{-HALF * scale:.1f})")  # fmt: skip
        outline = element("rect", x=REAR * scale, y=-HALF * scale, width=CAR.length * scale,
                          height=CAR.width * scale, rx=4, fill=color)  # fmt: skip
        figure.add("g", ahead + outline, class_=f"car{row}",
                   style=f"transform: translate({x[-1]:.1f}px, {middle}px)")  # fmt: skip

        line = np.array([[pixel(one["x"] + FRONT), level(one["speed"])] for one in seen])
        figure.path(line, stroke=color, stroke_width=2, stroke_linejoin="round")
        figure.add("circle", r=5, fill=color, stroke="@surface", stroke_width=2,
                   class_=f"dot{row}", style=speeds[-1][1])  # fmt: skip
        end = next(i for i, one in enumerate(seen) if one["speed"] < 0.02)
        hit = max(one["speed"] for one in seen[end - 2 : end])
        gap = 100 * (wall - seen[-1]["x"] - FRONT)
        words = f"hits the wall at {hit:.0f} m/s" if seen[-1]["contacts"] else (
            f"stops {gap:.0f} cm before the wall"
        )  # fmt: skip
        after = slower * end * 0.01
        figure.animate(f"end{row}", seconds, [
            (0, "opacity: 0"), (after, "opacity: 0"), (after + 0.15, "opacity: 1"),
            (seconds, "opacity: 1"),
        ])  # fmt: skip
        figure.text(left + 160, top - 9, words, "@quiet", class_=f"end{row}")
    figure.add("line", x1=left, x2=left + scale, y1=354, y2=354, stroke="@quiet", stroke_width=2)
    figure.text(left + scale + 8, 358, "1 m", "@quiet", class_="small")
    figure.save("with_and_without")


def stopping_distance() -> None:
    """What the way to a stop is made of, at several speeds."""
    braking = BRAKING.create("path")
    p = braking.params
    figure = Figure(760, 318, "The distance needed to stop, by speed")
    left, top, scale = 84.0, 62.0, 92.0
    parts = [("Reaction", "@blue"), ("Braking", "@orange"), ("Margin", "@aqua")]
    x = left
    for name, color in parts:
        figure.add("rect", x=x, y=18, width=12, height=12, rx=3, fill=color)
        figure.text(x + 18, 29, name)
        x += 110
    speeds = (1, 2, 3, 4, 6, 8)
    bottom = top + 34 * len(speeds)
    for meters in range(8):
        at = left + meters * scale
        figure.add("line", x1=at, x2=at, y1=top - 8, y2=bottom, stroke="@line")
        figure.text(at, bottom + 18, str(meters), "@quiet", text_anchor="middle", class_="small")
    figure.text(left + 3.5 * scale, bottom + 38, "Meters to a stop", "@quiet",
                text_anchor="middle", class_="small")  # fmt: skip
    for row, speed in enumerate(speeds):
        y = top + 34 * row
        whole = braking.stopping_distance(speed, CAR)
        lengths = [speed * p.reaction, whole - speed * p.reaction - p.margin, p.margin]
        figure.text(left - 10, y + 16, f"{speed} m/s", text_anchor="end")
        at = left
        for i, ((_, color), length) in enumerate(zip(parts, lengths, strict=True)):
            wide = length * scale
            shape = f"M{at:.1f},{y}h{max(wide - 2, 1):.1f}v22h{-max(wide - 2, 1):.1f}z"
            if i == 2:
                flat = wide - 4
                shape = (f"M{at:.1f},{y}h{flat:.1f}a4,4 0 0 1 4,4v14a4,4 0 0 1 -4,4"
                         f"h{-flat:.1f}z")  # fmt: skip
            figure.add("path", d=shape, fill=color)
            at += wide
        figure.text(at + 8, y + 16, f"{whole:.1f} m")
    figure.save("stopping_distance")


def one_beam() -> None:
    """How fast one beam gets shorter."""
    speed, angle, wall = 3.0, math.radians(40), 0.9
    figure = Figure(760, 330, "One LiDAR beam, and how fast it gets shorter")
    scale, at = 250.0, np.array([200.0, 276.0])
    place = lambda points: at + np.atleast_2d(points) * (scale, -scale)  # noqa: E731
    lidar = np.zeros(2)
    toward = np.array([math.cos(angle), math.sin(angle)])
    length = wall / toward[1]
    inside = min((FRONT - CAR.lidar_forward) / toward[0], HALF / toward[1])
    closing = speed * toward[0]

    y = place([0, wall])[0, 1]
    figure.add("rect", x=24, y=y - 14, width=712, height=14, fill="@wall")
    figure.path(place(CAR.corners() - (CAR.lidar_forward, 0)), closed=True, fill="@orange",
                opacity=0.85)  # fmt: skip
    beam = place([lidar, toward * length])
    figure.path(beam, stroke="@quiet", stroke_width=2)
    figure.path(place([lidar, toward * inside]), stroke="@text", stroke_width=5)

    tip = np.array([0.95, 0.0])  # the car's speed, as long as fits
    along = toward * (tip[0] * toward[0])
    figure.path(place([tip, along]), stroke="@quiet", stroke_width=1.5, stroke_dasharray="5 4")
    arrow(figure, place(lidar)[0], place(tip)[0], "@blue")
    arrow(figure, place(lidar)[0], place(along)[0], "@danger")
    turned = np.linspace(0, angle, 12)
    figure.path(place(0.3 * np.stack([np.cos(turned), np.sin(turned)], axis=1)),
                stroke="@quiet", stroke_width=1.5)  # fmt: skip
    figure.add("circle", cx=float(at[0]), cy=float(at[1]), r=6, fill="@text")
    figure.add("circle", cx=float(beam[1, 0]), cy=float(beam[1, 1]), r=6, fill="none",
               stroke="@danger", stroke_width=3)  # fmt: skip
    words = [(0.34, 0.10, f"θ = {math.degrees(angle):.0f}°"),
             (0.62, -0.1, f"v = {speed:.0f} m/s, the car"),
             (0.74, 0.34, f"v · cos θ = {closing:.1f} m/s, how fast the beam gets shorter"),
             (1.12, 0.78, f"r = {length:.2f} m, the whole beam"),
             (1.12, 0.70, f"{inside:.2f} m of it is over the car")]  # fmt: skip
    for x, up, text in words:
        px, py = place([x, up])[0]
        figure.text(float(px), float(py), text)
    figure.text(24, y - 22, "Wall", "@quiet")
    figure.text(24, y + 26, f"({length:.2f} - {inside:.2f}) / {closing:.1f} = "
                f"{(length - inside) / closing:.2f} s", class_="strong")  # fmt: skip
    figure.text(24, y + 46, "until this beam has no length left", "@quiet", class_="small")
    figure.save("one_beam")


def in_the_way() -> None:
    """Which beams end in the way of the car, and which ones beside it."""
    method = BRAKING.create("ittc")
    side, beside, ahead = HALF + method.params.side_margin, 0.5, 2.1
    figure = Figure(760, 344, "Beams that end in the way of the car count, the others do not")
    scale, at = 250.0, np.array([196.0, 150.0])
    place = lambda points: at + np.atleast_2d(points) * (scale, -scale)  # noqa: E731
    end = float(place([ahead, 0])[0, 0])
    band = place([[0, side], [ahead, -side]])
    figure.add("rect", x=24, y=float(band[0, 1]), width=end - 24,
               height=float(band[1, 1] - band[0, 1]), fill="@clear")  # fmt: skip
    for up in (1, -1):
        y = float(place([0, up * beside])[0, 1])
        figure.add("rect", x=24, y=y - 10 if up > 0 else y, width=end - 14, height=10,
                   fill="@wall")  # fmt: skip
    top, bottom = place([[0, beside], [0, -beside]])[:, 1]
    figure.add("rect", x=end, y=float(top) - 10, width=10, height=float(bottom - top) + 20,
               fill="@wall")  # fmt: skip
    chosen = math.radians(42)
    for angle in np.radians(np.arange(-78, 79, 6)):
        toward = np.array([math.cos(angle), math.sin(angle)])
        length = min(ahead / toward[0], beside / max(abs(toward[1]), 1e-9))
        counts = abs(length * toward[1]) < side
        hit = np.array([length * toward + (CAR.lidar_forward, 0)])
        now = Situation(hit, Odometry(3.0, 0.0), DriveCommand(9.0, 0.0), 0.0)
        assert (method.advise(now)[0].fastest < math.inf) == counts
        color = "@danger" if counts else "@quiet"
        if math.isclose(angle, chosen):
            figure.path(place([length * toward, [length * toward[0], 0]]), stroke="@text",
                        stroke_width=1.5, stroke_dasharray="5 4")  # fmt: skip
            x, y = place([length * toward[0], length * toward[1] / 2])[0]
            label = (float(x) + 9, float(y) - 14)
        figure.path(place([[0, 0], length * toward]), stroke=color,
                    stroke_width=2 if counts or math.isclose(angle, chosen) else 1,
                    opacity=1 if counts or math.isclose(angle, chosen) else 0.6)  # fmt: skip
        tip = place(length * toward)[0]
        figure.add("circle", cx=float(tip[0]), cy=float(tip[1]), r=4, fill=color)
    figure.text(*label, "r · sin θ = 0.50 m", stroke="@surface", stroke_width=6,
                paint_order="stroke", stroke_linejoin="round")  # fmt: skip
    figure.path(place(CAR.corners() - (CAR.lidar_forward, 0)), closed=True, fill="@orange")
    figure.add("circle", cx=float(at[0]), cy=float(at[1]), r=5, fill="@text")
    for x, color, words in ((24, "@danger", "In the way: counts"),
                            (200, "@quiet", "The car passes it: does not count")):  # fmt: skip
        figure.add("circle", cx=x + 6, cy=320, r=5, fill=color)
        figure.text(x + 20, 325, words)
    figure.add("rect", x=476, y=312, width=16, height=16, rx=3, fill="@clear")
    figure.text(500, 325, "The car and its side margin")
    figure.save("in_the_way")


def settings() -> None:
    """The same drive at a wall with other settings, one at a time."""
    far, fast = 2.5, 3.0
    figure = Figure(760, 330, "Speed on the way to a wall, for three values of each setting")
    top, bottom, wide = 118.0, 262.0, 200.0
    panels = [
        ("braking", (100, 80, 35), "{:g}%", "how hard, from where"),
        ("reaction", (0.0, 0.15, 0.3), "{:g} s", "how early"),
        ("margin", (0.05, 0.15, 0.5), "{:g} m", "where it stops"),
    ]
    for column, (name, values, unit, about) in enumerate(panels):
        left = 44.0 + 242 * column
        place = lambda gap, speed, left=left: (  # noqa: E731
            left + (1 - gap / far) * wide, bottom - speed / fast * (bottom - top))  # fmt: skip
        figure.text(left, 34, name, class_="strong")
        figure.text(left, 54, about, "@quiet", class_="small")
        for speed in range(4):
            y = place(0, speed)[1]
            figure.add("line", x1=left, x2=left + wide, y1=y, y2=y, stroke="@line")
            if not column:
                figure.text(left - 10, y + 4, str(speed), "@quiet", text_anchor="end",
                            class_="small")  # fmt: skip
        for gap in (2, 1, 0):
            figure.text(place(gap, 0)[0], bottom + 20, str(gap), "@quiet", text_anchor="middle",
                        class_="small")  # fmt: skip
        figure.add("rect", x=left + wide, y=top - 8, width=6, height=bottom - top + 8,
                   fill="@wall")  # fmt: skip
        colors = ("@orange", "@blue", "@aqua")
        for i, (value, color) in enumerate(zip(values, colors, strict=True)):
            seen = toward_a_wall(fast, 36.0, 4.0, mode="on", **{name: value})
            line = [place(40.0 - one["x"] - FRONT, one["speed"]) for one in seen
                    if one["contacts"] == 0 and 40.0 - one["x"] - FRONT < far]  # fmt: skip
            figure.path(np.array(line), stroke=color, stroke_width=2.5, stroke_linejoin="round")
            hit = seen[-1]["contacts"] > 0
            x, y = line[-1]
            if hit:
                figure.add("circle", cx=x, cy=y, r=7, fill="none", stroke="@danger",
                           stroke_width=3)  # fmt: skip
                figure.text(left + wide + 12, y + 5, "hits", class_="small")
            else:
                figure.add("circle", cx=x, cy=y, r=4.5, fill=color, stroke="@surface",
                           stroke_width=2)  # fmt: skip
            at = left + 68 * i
            figure.add("rect", x=at, y=74, width=12, height=12, rx=3, fill=color)
            figure.text(at + 17, 85, unit.format(value), class_="small")
    figure.text(380, bottom + 48, "Meters to the wall. Up: speed in m/s", "@quiet",
                text_anchor="middle", class_="small")  # fmt: skip
    figure.save("settings")


def same_moment() -> None:
    """What the two methods see in the same place."""
    sim = Simulation(generate(TrackOptions(seed=3, width=1.2)))
    line = sim.track.centerline[:, :2]
    sim.runtime.advance(0.02)
    best = None
    for _ in range(700):  # along the middle of the track, to its sharpest bend
        pose = sim.state.pose
        nearest = int(np.hypot(*(line - pose[:2]).T).argmin())
        spacing = np.hypot(*(line[nearest] - line[nearest - 1]))
        target = line[(nearest + round(0.9 / spacing)) % len(line)] - pose[:2]
        bend = 2 * math.sin(math.atan2(target[1], target[0]) - pose.heading) / np.hypot(*target)
        asked = DriveCommand(3.0, math.atan(CAR.wheelbase * bend))
        sim.command(asked)
        sim.runtime.advance(0.02)
        if sim.state.speed > 2.95 and (best is None or bend > best[0]):
            now = [sim.runtime.read(name).value for name in ("scan", "odometry")]
            best = (bend, *now, asked)
    _, scan, motion, asked = best
    points = hits(scan, CAR, motion, 0.0)

    figure = Figure(760, 330, "The two methods in the same bend, at the same moment")
    scale = 128.0
    for name, left, says in (("ittc", 0, "a wall in {0:.2f} s: brakes"),
                             ("path", 380, "nothing in the way: does not brake")):  # fmt: skip
        method = BRAKING.create(name)
        advice, drawing = method.advise(Situation(points, motion, asked, asked.steering))
        assert advice.acting == (name == "ittc")
        at = np.array([left + 80.0, 236.0])
        place = lambda some, at=at: at + np.asarray(some) * (scale, -scale)  # noqa: E731
        figure.text(left + 24, 32, f"Method {name}", class_="strong")
        seen = (points[:, 0] > -0.4) & (points[:, 0] < 2.2)
        seen &= (points[:, 1] < 1.4) & (points[:, 1] > -0.65)
        for x, y in place(points[seen][::3]):
            figure.add("circle", cx=float(x), cy=float(y), r=2, fill="@wall")
        for shape in drawing.shapes:
            ends = place(shape.points)
            if shape.kind == "area":
                figure.path(ends, closed=True, fill=f"@{shape.color}")
            elif shape.kind == "line":
                figure.path(ends, stroke="@danger", stroke_width=2)
                beam = shape.points[1] - shape.points[0]
            else:
                figure.add("circle", cx=float(ends[0, 0]), cy=float(ends[0, 1]), r=7,
                           fill="none", stroke="@danger", stroke_width=3)  # fmt: skip
        figure.path(place(CAR.corners()), closed=True, fill="@orange")
        if name == "ittc":
            r = np.hypot(*beam)
            inside = min((FRONT - CAR.lidar_forward) / beam[0], HALF / abs(beam[1])) * r
            says = says.format((r - inside) / (motion.speed * beam[0] / r))
        figure.text(left + 24, 54, says[0].upper() + says[1:], "@quiet")
    figure.add("line", x1=380, x2=380, y1=20, y2=310, stroke="@line")
    figure.save("same_moment")


def along_a_curve() -> None:
    """How far the body of the car can go along a curve."""
    curve, ahead = math.tan(0.17) / CAR.wheelbase, 1.75
    walls = np.concatenate([
        np.stack([np.full(120, ahead), np.linspace(-0.45, 1.5, 120)], axis=1),
        np.stack([np.linspace(-0.4, ahead, 120), np.full(120, -0.45)], axis=1),
    ])  # fmt: skip
    (room,), (touched,) = free_distances(walls, np.array([curve]), FRONT, REAR, HALF, HALF)
    figure = Figure(760, 372, "The car follows its curve until a corner touches the wall")
    scale, at = 172.0, np.array([110.0, 268.0])
    place = lambda some: at + np.atleast_2d(some) * (scale, -scale)  # noqa: E731
    x, y = place([ahead, -0.45])[0]
    figure.path(np.array([[place([-0.4, 0])[0, 0], y + 5], [x + 5, y + 5], [x + 5, 14.0]]),
                stroke="@wall", stroke_width=10, stroke_linejoin="miter")  # fmt: skip
    figure.path(place(lane(curve, FRONT, room, HALF)), closed=True, fill="@clear")

    def pose(gone: float) -> Pose:
        turned = curve * gone
        return Pose(math.sin(turned) / curve, (1 - math.cos(turned)) / curve, turned)

    axle = np.array([pose(gone)[:2] for gone in np.linspace(0, room, 30)])
    figure.path(place(axle), stroke="@blue", stroke_width=2.5)
    figure.path(place(CAR.corners()), closed=True, fill="@orange", opacity=0.35)
    seconds, steps = 5.0, []
    for i in range(25):
        now = pose(room * i / 24)
        px, py = place(now[:2])[0]
        turn = -math.degrees(now.heading)
        steps.append((0.4 + 2.4 * i / 24, f"transform: translate({px:.1f}px, {py:.1f}px) "
                                          f"rotate({turn:.1f}deg)"))  # fmt: skip
    steps = [(0.0, steps[0][1]), *steps, (seconds, steps[-1][1])]
    figure.animate("moving", seconds, steps)
    corners = CAR.corners() * (scale, -scale)
    ends = " ".join(f"{x:.1f},{y:.1f}" for x, y in corners)
    figure.add("g", element("polygon", points=ends, fill="none", stroke="@orange",
                            stroke_width=2.5, stroke_linejoin="round"),
               class_="moving", style=steps[-1][1])  # fmt: skip
    tx, ty = place(walls[touched])[0]
    figure.animate("touch", seconds, [(0, "opacity: 0"), (2.8, "opacity: 0"), (2.9, "opacity: 1"),
                                      (seconds, "opacity: 1")])  # fmt: skip
    figure.add("circle", cx=float(tx), cy=float(ty), r=8, fill="none", stroke="@danger",
               stroke_width=3, class_="touch")  # fmt: skip
    straight = ahead - FRONT
    for row, (color, text) in enumerate([
        ("@blue", f"The rear axle goes {room:.2f} m along this curve,"),
        (None, "then the front right corner touches the wall."),
        ("@quiet", f"Straight ahead, the wall is {straight:.2f} m away."),
    ]):  # fmt: skip
        if color:
            figure.add("rect", x=452, y=110 + 26 * row + (12 if row == 2 else 0), width=14,
                       height=3, fill=color)  # fmt: skip
        figure.text(474, 116 + 26 * row + (12 if row == 2 else 0), text, class_="small")
    figure.save("along_a_curve")


def strength() -> None:
    """How the strength of an assist mixes two commands."""
    asked, limit = 3.0, 1.0
    figure = Figure(760, 240, "How far each strength moves the driver's speed")
    left, scale, top = 150.0, 180.0, 62.0
    at = lambda speed: left + speed * scale  # noqa: E731
    for speed in range(4):
        figure.add("line", x1=at(speed), x2=at(speed), y1=top - 14, y2=top + 130, stroke="@line")
        figure.text(at(speed), top + 148, f"{speed} m/s", "@quiet", text_anchor="middle",
                    class_="small")  # fmt: skip
    figure.text(at(limit), 34, "The assist allows", "@quiet", text_anchor="middle")
    figure.text(at(asked), 34, "The driver asks", "@quiet", text_anchor="middle")
    for row, share in enumerate((0.3, 0.6, 1.0)):
        y = top + 20 + 46 * row
        advice = Advice(True, strength=share, fastest=limit)
        speed = merge(DriveCommand(asked, 0.0), [advice]).speed
        figure.text(left - 16, y + 5, f"{100 * share:.0f}%", text_anchor="end", class_="strong")
        figure.add("line", x1=at(limit), x2=at(asked), y1=y, y2=y, stroke="@line", stroke_width=6,
                   stroke_linecap="round")  # fmt: skip
        figure.add("line", x1=at(speed), x2=at(asked), y1=y, y2=y, stroke="@blue",
                   stroke_width=6, stroke_linecap="round")  # fmt: skip
        figure.add("circle", cx=at(speed), cy=y, r=8, fill="@blue", stroke="@surface",
                   stroke_width=2)  # fmt: skip
        figure.text(at(speed), y - 14, f"{speed:.1f}", text_anchor="middle")
    figure.save("strength")


def main() -> None:
    for draw in (
        with_and_without, stopping_distance, one_beam, in_the_way, same_moment, along_a_curve,
        settings, strength,
    ):  # fmt: skip
        draw()


if __name__ == "__main__":
    main()
