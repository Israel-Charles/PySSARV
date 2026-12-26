import numpy as np
import pytest

from pyssarv import demo
from pyssarv.core import Inputs
from pyssarv.demo.median import MedianFilter, median
from pyssarv.demo.signals import SIGNALS


def test_median_matches_numpy(backend):
    random = np.random.default_rng(1)
    for size in (1, 2, 7, 100):
        values = random.normal(size=size)
        assert median(values) == pytest.approx(np.median(values))


def test_modules_can_be_stepped_by_hand(backend):
    module = MedianFilter(MedianFilter.Params(window=3))
    results = [module.step(Inputs.of(signal=v), now=0.0)["filtered"] for v in (1.0, 9.0, 2.0, 3.0)]
    assert results == [1.0, 5.0, 2.0, 3.0]


def test_the_demo_runs_the_same_way_twice(backend):
    def run():
        runtime = demo.build()
        runtime.slots["signal"].tune(noise=0.3)
        values = []
        for step in range(100):
            if step == 50:
                runtime.slots["signal"].switch("square")
            runtime.advance(0.02)
            values.append(runtime.read("filtered").value)
        assert all(status.state == "stopped" for status in runtime.status())
        return values

    assert run() == run()


def test_the_wave_continues_when_retuned_and_swapped():
    runtime = demo.build()
    signal = runtime.slots["signal"]
    runtime.advance(0.42)
    phase = signal.current._phase
    signal.tune(frequency=1.0)
    runtime.advance(0.02)
    assert signal.current._phase == pytest.approx(phase + 0.02 * 1.0)
    signal.switch("square")
    runtime.advance(0.02)
    assert signal.current._phase == pytest.approx(phase + 0.02 * 1.0 + 0.02 * 0.5)


@pytest.mark.parametrize("name", ["sine", "square"])
def test_signals_stay_within_their_amplitude(name):
    shape = SIGNALS.create(name).shape
    assert max(abs(shape(phase)) for phase in np.linspace(0, 1, 50)) <= 1.0
