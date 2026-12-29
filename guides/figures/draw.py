"""Draws the figures of the guides, with the numbers taken from PySSARV itself.

    python guides/figures/draw.py             all of them
    python guides/figures/draw.py one_beam    only some

Each figure becomes two SVG files next to this script, one for light pages and one for dark ones.
"""

from __future__ import annotations

import sys

import braking
import field
import following
import gaps
import overview
import recovery
import steering
import together

PAGES = (overview, braking, steering, recovery, together, following, gaps, field)


def main(names: list[str]) -> None:
    figures = {draw.__name__: draw for page in PAGES for draw in page.FIGURES}
    for name in names or figures:
        figures[name]()


if __name__ == "__main__":
    main(sys.argv[1:])
