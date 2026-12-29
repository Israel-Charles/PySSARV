"""Drivers that pick a direction: gaps, disparities and the potential field."""

import math

import numpy as np
import pytest

from driving import BELOW, CAR, HALF, assisted, driving, go, hall, rounds, square, view
from pyssarv.driver import DRIVER
from pyssarv.driver._direction import ends, farthest_beam, longest
from pyssarv.driver.disparity_extender import DisparityExtender, extended
from pyssarv.driver.follow_gap import FollowGap
from pyssarv.driver.follow_gap_blaze import FollowGapBlaze
from pyssarv.driver.potential_field import PotentialField, push_of
from pyssarv.maps import TrackOptions, generate
from pyssarv.messages import Pose, Scan

METHODS = ["follow_gap", "disparity_extender", "follow_gap_blaze", "potential_field"]
ANGLES = np.radians(np.linspace(-135, 135, 1081))
STEP = ANGLES[1] - ANGLES[0]


def scan_of(ranges):
    return Scan(np.broadcast_to(np.asarray(ranges, float), 1081), ANGLES[0], STEP, 30.0)


def between(first, last, inside, outside):
    """A scan with one distance between two angles in degrees, and another one elsewhere."""
    degrees = np.degrees(ANGLES)
    return scan_of(np.where((degrees >= first) & (degrees <= last), inside, outside))


def aim(driver, scan):
    """Where a driver wants to go, in degrees to the left."""
    return math.degrees(driver.direction(view(scan=scan))[0])


# On a track


@pytest.mark.parametrize("backward", [False, True])
@pytest.mark.parametrize("width", [1.2, 2.0])
@pytest.mark.parametrize("method", METHODS)
def test_they_drive_a_lap_without_touching_a_wall(method, width, backward):
    track = generate(TrackOptions(seed=3, length=30.0, width=width))
    sim = driving(track, backward=backward, method=method, speed=3.0)
    far, _ = go(sim, 13.0)
    assert sim.state.contacts == 0
    assert far > 24.0


def test_they_hand_over_to_each_other_while_driving():
    sim = driving(generate(TrackOptions(seed=3, length=30.0)), method="follow_gap", speed=3.0)
    slot = sim.runtime.slots["driver"]
    slot.tune(gain=0.4)
    for method in ("disparity_extender", "potential_field", "follow_gap_blaze", "follow_wall"):
        go(sim, 3.0)
        slot.switch(method)
        assert (slot.params.mode, slot.params.speed) == ("on", 3.0)
        assert getattr(slot.params, "gain", 0.4) == 0.4
    far, _ = go(sim, 3.0)
    assert far > 5.0
    assert sim.state.contacts == 0


@pytest.mark.parametrize("way", BELOW)
@pytest.mark.parametrize("method", METHODS)
def test_they_take_square_corners_to_both_sides(method, way):
    sim = driving(square(), BELOW[way], method=method)
    assert way * rounds(sim, 13.0) > 0.4
    assert sim.state.contacts == 0


@pytest.mark.parametrize("method", ["follow_gap", "disparity_extender"])
@pytest.mark.parametrize("y", [-0.5, 0.0, 0.3])
def test_they_drive_around_a_box(method, y):
    sim = driving(hall(20.0, 3.0, [(7.0, 7.4, y - 0.2, y + 0.2)]), Pose(1.0, 0, 0), method=method)
    go(sim, 5.0)
    assert sim.state.pose.x > 8.0
    assert sim.state.contacts == 0


def test_a_field_gets_stuck_before_a_box_and_recovery_gets_it_out():
    track = hall(20.0, 3.0, [(7.0, 7.4, -0.2, 0.2)])
    sim = driving(track, Pose(1.0, 0.0, 0.0), method="potential_field")
    go(sim, 8.0)
    assert sim.state.pose.x < 7.0
    field = {"method": "potential_field"}
    sim = assisted(track, x=1.0, driver=field, brake_assist={}, recovery={})
    go(sim, 20.0)
    assert sim.state.pose.x > 8.0


@pytest.mark.parametrize("name", DRIVER.names())
@pytest.mark.parametrize("beams, around", [(1081, 270.0), (9, 270.0), (10, 270.0), (720, 360.0)])
def test_any_scan_gives_a_command_and_a_drawing(name, beams, around):
    step = math.radians(around) / (beams if around == 360 else beams - 1)
    random = np.random.default_rng(1).uniform(0.0, 12.0, beams)
    driver = DRIVER.create(name)
    for ranges in (np.zeros(beams), np.full(beams, 0.1), np.full(beams, 30.0), random):
        scan = Scan(ranges, -math.radians(around) / 2, step, 30.0)
        hit = ranges < 30.0
        command, drawing = driver.drive(view(ends(CAR, scan.angles[hit], ranges[hit]), scan))
        assert abs(command.steering) <= CAR.max_steering
        assert 0.0 <= command.speed <= driver.params.speed
        assert all(np.isfinite(shape.points).all() for shape in drawing.shapes)


@pytest.mark.parametrize("name", ["follow_gap", "disparity_extender", "potential_field"])
def test_the_wheels_turn_by_a_share_of_the_angle(name):
    scan = between(5, 60, 6.0, 1.0)
    driver = DRIVER.create(name)
    toward = driver.direction(view(scan=scan))[0]
    assert toward > 0.05
    for gain in (0.1, 0.4):
        driver.params = driver.params.changed({"gain": gain})
        command, _ = driver.drive(view(scan=scan))
        assert command.steering == pytest.approx(min(gain * toward, CAR.max_steering))


# Follow the gap


def test_the_longest_run_and_the_middle_of_the_farthest():
    chosen = np.array([1, 0, 1, 1, 1, 0, 1, 1], dtype=bool)
    assert longest(chosen) == (2, 5)
    assert longest(np.zeros(3, dtype=bool)) == (0, 0)
    assert farthest_beam(np.array([1.0, 5.0, 3.0, 5.0, 5.0, 5.0, 2.0])) == 4


def test_it_aims_at_the_middle_of_the_widest_gap_or_at_its_farthest_beam():
    degrees = np.degrees(ANGLES)
    ranges = np.where((degrees > 10) & (degrees < 50), 5.0, 1.0)
    ranges = np.where((degrees > 44) & (degrees < 46), 6.0, ranges)
    ranges = np.where((degrees > -40) & (degrees < -30), 9.0, ranges)  # deeper, but narrow
    assert aim(FollowGap(), scan_of(ranges)) == pytest.approx(30.0, abs=0.3)
    farthest = FollowGap(FollowGap.Params(aim="farthest"))
    assert aim(farthest, scan_of(ranges)) == pytest.approx(45.0, abs=0.3)


def test_of_two_gaps_about_as_wide_it_takes_the_one_closer_to_straight_ahead():
    def two(left):
        """One gap of 30 degrees that begins 30 degrees to the right, and one on the left."""
        ahead, aside = between(-60, -30, 5.0, 1.0), between(10, 10 + left, 5.0, 1.0)
        return scan_of(np.maximum(ahead.ranges, aside.ranges))

    assert aim(FollowGap(), two(28)) == pytest.approx(24.0, abs=0.3)
    assert aim(FollowGap(), two(20)) == pytest.approx(-45.0, abs=0.3)


def test_the_bubble_covers_its_radius_and_not_more():
    # One post at 1 m, straight ahead. A bubble of 0.5 m hides 30 degrees on both sides of it.
    params = FollowGap.Params(bubble=0.5, depth=0)
    scan = between(-0.1, 0.1, 1.0, 5.0)
    toward, (gap, bubble, *_) = FollowGap(params).direction(view(scan=scan))
    assert abs(math.degrees(toward)) == pytest.approx(60.0, abs=0.3)
    angles = np.degrees(np.arctan2(gap.points[1:, 1], gap.points[1:, 0] - CAR.lidar_forward))
    assert (np.abs(angles).min(), np.abs(angles).max()) == pytest.approx((30.0, 90.0), abs=0.3)
    radius = np.hypot(bubble.points[:, 0] - CAR.lidar_forward - 1.0, bubble.points[:, 1])
    assert radius == pytest.approx(0.5)


def test_beams_that_do_not_reach_far_are_no_gap():
    scan = between(20, 40, 8.0, 2.0)  # 2 m is 25% of 8 m
    assert aim(FollowGap(), scan) == pytest.approx(30.0, abs=0.3)
    everything = FollowGap(FollowGap.Params(depth=20))
    assert aim(everything, scan) != pytest.approx(30.0, abs=5.0)


# The disparity extender


@pytest.mark.parametrize("mirrored", [False, True])
def test_edges_are_extended_by_what_the_car_needs(mirrored):
    # A wall 4 m away ends straight ahead. Behind it, the way is free for 8 m.
    ranges = np.where(ANGLES < 0, 4.0, 8.0)[:: -1 if mirrored else 1]
    edges = np.flatnonzero(np.abs(np.diff(ranges)) > 0.2)
    reach = extended(ranges, edges, 0.35, STEP)
    beside = np.degrees(ANGLES[reach > 7.9]) * (-1 if mirrored else 1)
    assert beside.min() == pytest.approx(math.degrees(math.asin(0.35 / 4.0)), abs=0.3)
    assert (reach <= ranges).all()


def test_an_edge_does_not_make_nearer_beams_longer():
    ranges = np.full(1081, 8.0)
    ranges[500:510], ranges[512:520] = 4.0, 2.0
    edges = np.flatnonzero(np.abs(np.diff(ranges)) > 0.2)
    reach = extended(ranges, edges, 0.35, STEP)
    assert (reach <= ranges).all()
    assert (reach[512:520] == 2.0).all()
    assert (reach[500:512] == 2.0).all()


def test_the_car_fits_along_the_beam_it_picks():
    random = np.random.default_rng(2)
    for _ in range(50):
        ranges = np.full(1081, 9.0)
        for first in random.integers(0, 1000, 8):
            ranges[first : first + 60] = random.uniform(1.0, 6.0)
        toward, (*_, line, _) = DisparityExtender().direction(view(scan=scan_of(ranges)))
        far = np.hypot(*(line.points[1] - line.points[0]))
        turned = ANGLES - toward
        along, beside = ranges * np.cos(turned), ranges * np.sin(turned)
        in_the_way = (np.abs(beside) < HALF) & (along > 0) & (along < 0.95 * far)
        assert not in_the_way.any()


@pytest.mark.parametrize("margin", [0.0, 0.3])
def test_it_passes_beside_an_edge_and_not_at_it(margin):
    # The way ahead is blocked at 2 m, and free on the left of it.
    scan = between(0, 60, 9.0, 2.0)
    params = DisparityExtender.Params(margin=margin)
    beside = math.degrees(math.asin((HALF + margin) / 2.0))
    _, (free, edges, *_) = DisparityExtender(params).direction(view(scan=scan))
    assert len(edges.points) == 2
    away = np.hypot(free.points[1:, 0] - CAR.lidar_forward, free.points[1:, 1])
    angles = np.degrees(np.arctan2(free.points[1:, 1], free.points[1:, 0] - CAR.lidar_forward))
    assert angles[away > 8.9].min() == pytest.approx(beside, abs=1.0)
    assert angles[away > 8.9].max() == pytest.approx(60.0 - beside, abs=1.0)


# The gap follower of blaze_racer. What it should do comes from the original code.


@pytest.mark.parametrize(
    "center, first, second",
    [
        (0.05, (0.02617993877984, 4.0), (0.16580627893938, 1.5)),
        (0.2, (0.10035643198959, 2.5), (0.16580627893938, 1.5)),
        (-0.5, (-0.24870941840925, 1.5), (-0.16362461737453, 1.5)),
    ],
)
def test_the_port_agrees_with_the_original(center, first, second):
    scan = scan_of(1 + 8 * np.exp(-((ANGLES - center) ** 2) / 0.1))
    others = {"bubble_radius": 150, "best_point_conv_size": 400, "fov_degrees": 120.0}
    for values, expected in (({}, first), ({**others, "preprocess_conv_size": 8}, second)):
        driver = FollowGapBlaze(FollowGapBlaze.Params(speed=9.0, **values))
        command, _ = driver.drive(view(scan=scan))
        assert (command.steering, command.speed) == pytest.approx(expected)


# The potential field


def test_a_long_wall_pushes_straight_away_from_itself():
    angles = np.linspace(-math.pi / 2, math.pi / 2, 4001)
    for away in (0.5, 1.0):
        ranges = away / np.maximum(np.sin(angles), 1e-9)  # on the left
        push = push_of(angles, ranges, 1000.0, angles[1] - angles[0])
        assert push[1] == pytest.approx(-math.pi / 4 / away, rel=0.01)
    push = push_of(angles, ranges, 0.9, angles[1] - angles[0])
    assert push == pytest.approx([0.0, 0.0])


def test_it_steers_away_from_the_nearer_side_and_straight_between_two():
    degrees = np.degrees(ANGLES)
    near_left = scan_of(np.where(degrees > 0, 0.6, 1.2))
    assert aim(PotentialField(), near_left) < -5.0
    assert aim(PotentialField(), scan_of(1.0)) == pytest.approx(0.0, abs=0.5)
    strong = PotentialField(PotentialField.Params(pull=9.0))
    assert aim(PotentialField(), near_left) < aim(strong, near_left) < 0.0


def test_it_turns_aside_but_never_around():
    assert aim(PotentialField(), between(-30, 90, 0.3, 5.0)) == pytest.approx(-90.0)
