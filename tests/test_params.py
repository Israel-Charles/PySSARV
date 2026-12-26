from typing import Literal

import pytest

from pyssarv.core import ParamError, Params, describe, param


class Example(Params):
    speed: float = param(2.0, min=0.0, max=5.0, step=0.1, unit="m/s", help="Top speed.")
    count: int = param(3, min=1)
    on: bool = False
    mode: Literal["slow", "fast"] = "slow"


def test_changed_returns_a_checked_copy():
    before = Example()
    after = before.changed({"speed": 3, "mode": "fast"})
    assert (after.speed, after.mode, after.count) == (3.0, "fast", 3)
    assert before == Example()


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"speed": 9}, "speed: .*less than or equal to 5"),
        ({"speed": float("nan")}, "speed: "),
        ({"count": 1.5}, "count: "),
        ({"mode": "warp"}, "mode: "),
        ({"sped": 1}, "sped: unknown parameter"),
    ],
)
def test_bad_values_are_refused_with_the_name(changes, message):
    with pytest.raises(ParamError, match=message):
        Example().changed(changes)


def test_parameters_cannot_be_changed_in_place():
    with pytest.raises(ValueError, match="frozen"):
        Example().speed = 1.0


def test_describe_lists_what_a_control_needs():
    speed, count, on, mode = describe(Example(speed=4.0))
    assert (speed.kind, speed.value, speed.default) == ("float", 4.0, 2.0)
    assert (speed.min, speed.max, speed.step, speed.unit) == (0.0, 5.0, 0.1, "m/s")
    assert speed.help == "Top speed."
    assert (count.kind, count.min, count.max) == ("int", 1, None)
    assert on.kind == "bool"
    assert (mode.kind, mode.choices) == ("choice", ("slow", "fast"))


def test_unsupported_types_are_refused():
    class Bad(Params):
        values: tuple[float, ...] = ()

    with pytest.raises(TypeError, match="values"):
        describe(Bad)
