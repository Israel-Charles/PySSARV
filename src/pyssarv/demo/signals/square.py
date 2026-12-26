from pyssarv.core import param
from pyssarv.demo.signals import SIGNALS, Signal


@SIGNALS.register("square")
class Square(Signal):
    """A signal that jumps between two values."""

    class Params(Signal.Params):
        duty: float = param(
            0.5, min=0.0, max=1.0, step=0.05, help="Share of each cycle spent high."
        )

    def shape(self, phase: float) -> float:
        return 1.0 if phase < self.params.duty else -1.0
