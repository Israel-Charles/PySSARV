"""The figures of the first page."""

from __future__ import annotations

from figure import Figure

from pyssarv.control import merge
from pyssarv.messages import Advice, DriveCommand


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


FIGURES = (strength,)
