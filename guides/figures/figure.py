"""An SVG drawing for light and for dark pages."""

from __future__ import annotations

from html import escape
from pathlib import Path

import numpy as np

HERE = Path(__file__).parent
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
