"""Messages, and what modules remember, as plain data and back."""

import contextlib
import json
import math
import random
from collections import deque
from dataclasses import dataclass

import numpy as np
import pytest

from driving import assisted
from pyssarv.car_specs import CarSpecs
from pyssarv.maps import TrackOptions, generate
from pyssarv.messages import (
    Advice,
    CarState,
    ControlState,
    Drawing,
    Pose,
    Scale,
    Scan,
    Shape,
    Telemetry,
)
from pyssarv.record import plain
from pyssarv.record.plain import PlainError, dump, dump_memory, load, load_memory
from pyssarv.sim import Simulation

STATE = CarState(Pose(0.1, -2.0, 3.0), 1.5, -0.0, 0.2, 0.3, 1 / 3, True, 2, 1)


def there_and_back(value, **options):
    return load(*dump(value, **options))


@pytest.mark.parametrize(
    "value",
    [
        True,
        None,
        "a word",
        (1, 2.5, "x", (None,)),
        STATE,
        Pose(1.0, 2.0, 3.0),
        Advice(acting=True, fastest=2.0, fastest_back=math.inf),
        ControlState("driver", False, ("recovery",), ()),
        Telemetry(1.0, 2.0, 0.1, 5.0, 1.0, 11.6, 30.0, 25.0, "", False, 0.59),
        CarSpecs(length=0.5),
        [1, [2.0]],
        {1: "a", (2, 3): [4]},
        {5, 6},
    ],
)
def test_a_value_comes_back_the_same(value):
    back = there_and_back(value)
    assert back == value
    assert type(back) is type(value)


def test_every_float_comes_back_exactly():
    numbers = np.random.default_rng(1).standard_normal(600) * 10.0 ** np.arange(-300, 300)
    some = (*numbers.tolist(), -0.0, 5e-324, math.inf, -math.inf)
    back = there_and_back(some)
    assert [value.hex() for value in back] == [value.hex() for value in some]
    assert math.isnan(there_and_back(math.nan))


@pytest.mark.parametrize("type_", ["f8", "f4", "i8", "i4", "u4", "u1", "?"])
def test_arrays_keep_their_type_and_shape(type_):
    array = np.random.default_rng(2).integers(0, 2, (3, 7)).astype(type_)
    back = there_and_back(array)
    assert back.dtype == array.dtype
    np.testing.assert_array_equal(back, array)
    assert there_and_back(np.empty((0, 2))).shape == (0, 2)


def test_a_scan_in_whole_millimeters_is_small_and_exact():
    ranges = np.arange(0, 65000, 60) / 1000
    encoding, data = dump(Scan(ranges, -2.35, 0.004, 65.0))
    assert len(data) < 2.3 * len(ranges)
    back = load(encoding, data)
    assert back.ranges.tobytes() == ranges.tobytes()
    assert not back.ranges.flags.writeable


@pytest.mark.parametrize("odd", [0.0005, -0.001, -0.0, 65.536, math.nan, math.inf])
def test_other_distances_are_not_rounded(odd):
    array = np.array([1.0, 2.0, 3.0, 4.0, 5.0, odd])
    assert there_and_back(array).tobytes() == array.tobytes()


def test_a_drawing_is_rounded_to_what_can_be_seen():
    points = np.random.default_rng(3).uniform(-20, 20, (500, 2))
    colors = Scale("room", points[:, 0] / 1000, 0.0, 1.0)
    drawing = Drawing((Shape("dots", points, colors), Shape("line", points[:2], "red")), True)
    encoding, data = dump(drawing, exact=False)
    back = load(encoding, data)
    assert len(data) < 5 * points.size
    assert np.abs(back.shapes[0].points - points).max() < 0.001
    np.testing.assert_allclose(back.shapes[0].color.values, colors.values, rtol=1e-6)
    assert back.shapes[1].color == "red"


def test_a_track_comes_back_the_same():
    track = generate(TrackOptions(seed=4))
    back = there_and_back(track)
    np.testing.assert_array_equal(back.free, track.free)
    assert back.centerline.tobytes() == track.centerline.tobytes()
    assert (back.name, back.origin, back.start_line) == (track.name, track.origin, track.start_line)
    assert back.start == track.start


def test_a_field_that_is_new_gets_its_default():
    encoding, data = dump(Advice(acting=True))
    body = json.loads(data)
    del body["priority"]
    body["of old"] = 1
    assert load(encoding, json.dumps(body).encode()) == Advice(acting=True)


def test_what_modules_remember_comes_back_the_same():
    sim = assisted(generate(TrackOptions(seed=3)), driver={}, steer_assist={}, recovery={})
    sim.runtime.advance(3.0)
    topics = sim.runtime.bus.topics()
    inputs = {id(one.latest.value): (name, one.latest.count) for name, one in topics.items()
              if one.latest and not isinstance(one.latest.value, bool)}  # fmt: skip
    for slot in sim.runtime.slots.values():
        module = slot.current
        data = dump_memory(module, inputs)
        memory, left = load_memory(data, lambda name, count: topics[name].latest.value)
        assert left == []
        assert memory.keys() == vars(module).keys() - {"params"}
        fresh = type(module)(module.params)
        vars(fresh).update(memory)
        assert dump_memory(fresh, inputs) == data, slot.name
    physics = load_memory(
        dump_memory(sim.runtime.slots["physics"].current, inputs),
        lambda name, count: topics[name].latest.value,
    )[0]
    assert physics["_track"] is sim.track  # and not a copy, since modules compare it


class Diary:
    def __init__(self):
        self.pages = deque([1, 2, 3], maxlen=5)


@dataclass
class Forgetful:
    kept: int = 1


class Rememberer:
    def __init__(self):
        self.params = "left alone"
        self.number = 5
        self.diary = Diary()
        self.random = np.random.default_rng(6)
        self.run = lambda: None
        self.array = np.arange(3.0)


def test_only_what_cannot_be_stored_is_left_out():
    one = Rememberer()
    one.random.standard_normal(3)
    here = {__name__.partition(".")[0]}
    memory, left = load_memory(dump_memory(one, {}, here), None, here)
    assert left == ["run"]
    assert memory["number"] == 5
    assert memory["diary"].pages == deque([1, 2, 3], maxlen=5)
    assert memory["random"].standard_normal() == one.random.standard_normal()
    memory["array"][0] = 7.0  # it is its own, so it can change it
    assert load_memory(dump_memory(one, {}), None)[1] == ["diary", "run"]


def test_a_thing_that_contains_itself_is_refused():
    loop = []
    loop.append(loop)
    with pytest.raises(PlainError):
        dump(loop)


@pytest.mark.parametrize("value", [print, open, object(), Forgetful(), 1j, np.array(["a"])])
def test_other_things_are_refused(value):
    with pytest.raises(PlainError):
        dump(value)


@pytest.mark.parametrize(
    "body",
    [
        {"~": "os:system", "command": "echo no"},
        {"~": "subprocess:Popen", "args": "echo no"},
        {"~": "builtins:eval"},
        {"~": "pyssarv.cli:main"},
        {"~": "pyssarv.__main__:main"},
        {"~": "pyssarv.sim:Simulation"},
        {"~": "pyssarv.record.plain:importlib"},
        {"~": "pyssarv.messages:np"},
        {"~": "pyssarv.nothing:Here"},
        {"~": "tempfile:_TemporaryFileCloser", "name": "/tmp/x"},
        {"~": "input", "topic": "scan", "count": 1},
        {"~": "random", "state": {"~": "dict", "of": [["bit_generator", "Generator"]]}},
        {"~": "array", "type": "O", "shape": [1], "at": 0},
        {"~": "array", "type": "<f8", "shape": [10**12], "at": 0},
        {"~": "array", "type": "<f8", "shape": [-1], "at": 0},
        {"~": "number", "type": "O", "is": 1},
        {"~": "unknown"},
        {"no kind": 1},
    ],
)
def test_data_can_only_fill_in_what_is_known(body):
    with pytest.raises(PlainError):
        load("json", json.dumps(body).encode())


def test_damaged_data_is_refused_and_nothing_else_happens():
    chance = random.Random(7)
    whole = [dump(STATE), dump(generate(TrackOptions(length=20.0))), dump(np.arange(4.0))]
    for _ in range(1500):
        encoding, data = chance.choice(whole)
        data = bytearray(data[: chance.randrange(len(data))] if chance.random() < 0.3 else data)
        for _ in range(chance.randint(1, 5)):
            if data:
                data[chance.randrange(min(len(data), 300))] = chance.randrange(256)
        with contextlib.suppress(PlainError):
            load(encoding, bytes(data))


def test_a_driver_that_is_not_ours_is_only_filled_in_when_it_is_trusted():
    encoding, data = plain.dump(Forgetful(2), trusted={__name__})
    assert load(encoding, data, {__name__}) == Forgetful(2)
    with pytest.raises(PlainError):
        load(encoding, data)


def test_the_simulated_lidar_reports_whole_millimeters():
    sim = Simulation(generate(TrackOptions(seed=1)))
    sim.runtime.advance(0.1)
    scan = sim.runtime.read("scan").value
    assert len(dump(scan)[1]) < 2.3 * scan.ranges.size
    sim.runtime.slots["lidar"].tune(max_range=2.0)
    sim.runtime.advance(0.1)
    scan = sim.runtime.read("scan").value
    assert scan.ranges.max() == scan.max_range == 2.0
