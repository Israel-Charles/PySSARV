import math

import pytest

from pyssarv.core import Bus, Inputs, Stamped, WiringError


def test_readers_get_the_latest_value():
    bus = Bus()
    topic = bus.writer("speed", float, owner="car")
    assert bus.reader("speed", float).latest is None
    topic.write(1.0, now=0.1)
    topic.write(2.0, now=0.2)
    assert bus.reader("speed", float).latest == Stamped(2.0, 0.2, 2)


def test_a_topic_has_one_writer():
    bus = Bus()
    bus.writer("speed", float, owner="car")
    bus.writer("speed", float, owner="car")
    with pytest.raises(WiringError, match="'other' cannot write topic 'speed': 'car'"):
        bus.writer("speed", float, owner="other")


def test_types_must_match():
    bus = Bus()
    topic = bus.writer("speed", float, owner="car")
    with pytest.raises(WiringError, match="carries float, not int"):
        bus.reader("speed", int)
    with pytest.raises(TypeError, match="takes float, got str"):
        topic.write("fast", now=0.0)


def test_inputs_report_age_and_news():
    inputs = Inputs({"a": Stamped(7, 1.0, 3), "b": None}, now=1.5, seen={"a": 3})
    assert (inputs["a"], inputs["b"]) == (7, None)
    assert (inputs.age("a"), inputs.age("b")) == (0.5, math.inf)
    assert not inputs.is_new("a")
    assert not inputs.is_new("b")
    assert Inputs({"a": Stamped(7, 1.0, 4)}, now=1.5, seen={"a": 3}).is_new("a")
    with pytest.raises(KeyError):
        inputs["c"]
