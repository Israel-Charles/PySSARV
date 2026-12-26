import math

from pyssarv.demo.signals import SIGNALS, Signal


@SIGNALS.register("sine")
class Sine(Signal):
    """A smooth wave."""

    def shape(self, phase: float) -> float:
        return math.sin(2 * math.pi * phase)
