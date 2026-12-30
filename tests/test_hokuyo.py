import math

import numpy as np
import pytest

from pyssarv.car.hokuyo import Hokuyo, scip
from pyssarv.core import Inputs

SHAPE = scip.Shape(0, 1080, 540, 1440, 40.0, "UST-10LX")


# The text


def test_numbers_are_written_as_in_the_specification():
    assert scip.decode(b"CB", 2) == [1234]
    assert scip.decode(b"1Dh", 3) == [5432]
    assert scip.decode(b"m2@0", 4) == [16000000]
    numbers = np.array([0, 4, 21, 5432, 65533, 64**3 - 1])
    assert scip.decode(scip.encode(numbers, 3), 3).tolist() == numbers.tolist()
    for wrong in (b"1D", b"1D ", b"1D\xff"):
        with pytest.raises(scip.ScipError):
            scip.decode(wrong, 3)


def test_requests():
    assert scip.request(scip.VERSION) == b"VV\n"
    assert scip.scans(SHAPE) == "MD0000108000000"
    assert scip.reply("QT", "00") == b"QT\n00P\n\n"


def test_scans_are_found_however_they_arrive():
    distances = np.random.default_rng(1).integers(0, 65534, 1081)
    sent = scip.scan_reply("MD0000108000000", 1_234_567, distances)
    assert max(map(len, sent.split(b"\n"))) == 65
    for piece in (1, 100, 5000):
        replies, found = scip.Replies(), []
        stream = scip.reply("MD0000108000000", "00") + sent * 2
        for at in range(0, len(stream), piece):
            found += replies.feed(stream[at : at + piece])
        assert [one.status for one in found] == ["00", "99", "99"]
        clock, measured = scip.measured(found[2])
        assert clock == 1_234_567
        assert measured.tolist() == distances.tolist()


def test_damaged_scans_are_never_taken_for_good_ones():
    distances = np.arange(1081) * 9
    sent = scip.scan_reply("MD0000108000000", 5, distances)
    for at in range(len("MD0000108000000\n"), len(sent), 7):
        damaged = bytearray(sent)
        damaged[at] ^= 0x01
        for one in scip.Replies().feed(bytes(damaged) + b"\n\n"):
            if one.status == scip.SCAN:
                with pytest.raises(scip.ScipError):
                    scip.measured(one)


def test_something_else_on_that_port_is_noticed():
    replies, random = scip.Replies(), np.random.default_rng(1)
    noise = random.bytes(150_000).replace(b"\n", b" ")
    with pytest.raises(scip.ScipError, match="not a Hokuyo"):
        replies.feed(noise)
    assert scip.Replies().feed(b"HTTP/1.1 400 Bad Request\n\n\n\n") == []


def test_the_lidar_says_how_it_measures():
    about = (b"MODL:UST-10LX;", b"DMIN:20;", b"DMAX:30000;", b"ARES:1440;", b"AMIN:0;",
             b"AMAX:1080;", b"AFRT:540;", b"SCAN:2400;")  # fmt: skip
    (found,) = scip.Replies().feed(scip.reply("PP", "00", *about))
    assert scip.shape(found) == SHAPE
    assert SHAPE.beams == 1081
    assert math.degrees(SHAPE.first_angle) == pytest.approx(-135)
    assert math.degrees(SHAPE.step) == pytest.approx(0.25)
    for wrong in (about[:-1], (*about[:-1], b"SCAN:fast;"), (*about, b"AFRT:2000;")):
        (found,) = scip.Replies().feed(scip.reply("PP", "00", *wrong))
        with pytest.raises(scip.ScipError):
            scip.shape(found)


# The module


class Pretend:
    """Stands in for the connection."""

    shape, about = SHAPE, "test"

    def __init__(self, distances):
        self.distances = distances

    def poll(self):
        return self.distances

    def close(self):
        pass


def step(distances, **params):
    module = Hokuyo(Hokuyo.Params(**params))
    module._scanner = Pretend(np.asarray(distances))
    return module.step(Inputs.of(car_specs=None), 0.0)


def test_a_scan_goes_from_right_to_left():
    out = step(np.arange(1081) + 1000)
    scan = out["scan"]
    assert scan.ranges[[0, 540, 1080]] == pytest.approx([1.0, 1.54, 2.08])
    assert scan.angles[[0, 540, 1080]] == pytest.approx([-math.radians(135), 0, math.radians(135)])
    assert out["hokuyo"].ready
    x, y = out["draw_lidar"].shapes[0].points[540]
    assert (x, y) == pytest.approx((0.27 + 1.54, 0))


def test_upside_down_swaps_left_and_right():
    scan = step(np.arange(1081) + 1000, upside_down=True)["scan"]
    assert scan.ranges[[0, 1080]] == pytest.approx([2.08, 1.0])
    assert scan.angles[[0, 540, 1080]] == pytest.approx([-math.radians(135), 0, math.radians(135)])


def test_what_is_not_measured_counts_as_far_away():
    distances = np.full(1081, 2000)
    distances[:4] = (4, 21, 65533, 12000)
    ranges = step(distances, max_range=10.0)["scan"].ranges
    assert ranges[:5] == pytest.approx([10, 0.021, 10, 10, 2])


@pytest.mark.parametrize(
    ("value", "share", "problem"),
    [(4, 0.3, "covered: 30%"), (65533, 0.95, "blind: only 5%"), (4, 0.1, ""), (65533, 0.8, "")],
)
def test_a_scan_that_cannot_be_trusted_is_not_passed_on(value, share, problem):
    distances = np.full(1081, 2000)
    distances[: round(share * 1081)] = value
    out = step(distances)
    assert out["hokuyo"].problem.startswith(problem)
    assert ("scan" in out) == out["hokuyo"].ready == (not problem)
