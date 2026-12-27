"""Help after a crash. Each file in this folder adds a way to get going again."""

from __future__ import annotations

from typing import ClassVar

from pyssarv.assist import Assist
from pyssarv.core import Family, param


class Recovery(Assist):
    """Frees a car that is stuck, then gives it back to the driver."""

    topic: ClassVar = "recovery"

    class Params(Assist.Params):
        priority: int = param(
            7, min=1, max=9, shared=True, help="The assist with the highest has the last word."
        )


RECOVERY = Family("recovery", Recovery, package=__name__)
