import pytest

from pyssarv.car.vesc.battery import Gauge, cells_of, charge


@pytest.mark.parametrize(
    ("volts", "cut_end", "cells"),
    [
        (12.6, 0.0, 3),
        (11.8, 8.0, 3),  # the limit of a VESC that was not set for a battery
        (9.9, 0.0, 3),
        (16.8, 0.0, 4),
        (14.8, 9.0, 4),  # set for another battery
        (12.7, 12.0, 4),  # nearly empty, which looks like three full ones
        (7.4, 6.0, 2),
        (0.0, 0.0, 1),
    ],
)
def test_the_cells_are_counted(volts, cut_end, cells):
    assert cells_of(volts, cut_end) == cells


def test_the_charge_goes_from_empty_to_full():
    assert charge(12.6, 3) == 1
    assert charge(13.0, 3) == 1
    assert charge(9.0, 3) == 0
    assert charge(3 * 3.84, 3) == pytest.approx(0.5)
    steps = [charge(9.5 + i / 10, 3) for i in range(32)]
    assert steps == sorted(steps)


def test_dips_while_the_motor_works_hardly_count():
    gauge = Gauge(3)
    full = gauge.update(12.6, 0.1, 0.0)
    assert full == 1
    for i in range(100):
        working = gauge.update(11.4, 20.0, i / 100)
    assert working > 0.95
    for i in range(1000):
        resting = gauge.update(11.52, 0.1, 1 + i / 100)
    assert resting == pytest.approx(0.5, abs=0.02)
    assert gauge.cells == 3
