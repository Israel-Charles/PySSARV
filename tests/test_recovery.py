import math

import numpy as np
import pytest

from driving import CAR, FRONT, HALF, assisted, hall, hold
from pyssarv.assist import Situation
from pyssarv.assist.recovery.back_out import _biggest_gap, _leads_back
from pyssarv.assist.recovery.memory import Memory
from pyssarv.maps import TrackOptions, generate
from pyssarv.messages import DriveCommand, Odometry, Pose
from pyssarv.sim import PHYSICS

# A hall that ends after 10 m, closed on the left there and open on the right, or the other way.
OPEN = {side: hall(10.0, 4.0, [(4.0, 10.0, *sorted((side * 0.4, side * 2.0)))]) for side in (1, -1)}


def advice(sim):
    return sim.runtime.read("recovery").value


def crash(track, physics="single_track", at_walls="slide", steering=0.0, x=6.5, y=0.0, **values):
    """Drive into the wall at the end, until recovery starts or 3 s have passed."""
    others = {name: values.pop(name) for name in ("brake_assist",) if name in values}
    sim = assisted(track, physics, x, y, recovery=values, **others)
    sim.runtime.slots["physics"].tune(at_walls=at_walls)
    for _ in range(150):
        hold(sim, 0.02, 2.0, steering)
        if advice(sim).acting:
            break
    return sim


def back_up(sim, speed=2.0, steering=0.0):
    """Go on until recovery gives the car back. Returns the lowest speed and the steering."""
    slowest, angles = 0.0, []
    for _ in range(300):
        if not advice(sim).acting:
            break
        hold(sim, 0.02, speed, steering)
        slowest = min(slowest, sim.state.speed)
        if advice(sim).acting:
            angles.append(advice(sim).steering)
    return slowest, angles


# When it starts and ends


@pytest.mark.parametrize("physics", PHYSICS.names())
@pytest.mark.parametrize("at_walls", ["slide", "stop"])
def test_a_car_at_a_wall_backs_up_and_is_given_back(physics, at_walls):
    sim = crash(hall(10.0), physics, at_walls)
    assert advice(sim).doing == "backing up"
    assert sim.runtime.read("control").value.helping == ("recovery",)
    before = sim.state.pose
    slowest, _ = back_up(sim)
    assert -0.85 < slowest < -0.7
    gone = math.hypot(sim.state.pose.x - before.x, sim.state.pose.y - before.y)
    assert 0.45 < gone < 0.65
    hold(sim, 0.4, 2.0)
    assert sim.state.speed > 0.5


def test_with_braking_the_car_never_touches_the_wall():
    sim = crash(hall(10.0), brake_assist={})
    assert advice(sim).acting
    for _ in range(3):
        back_up(sim)
        hold(sim, 1.0, 2.0)
    assert sim.state.contacts == 0


def test_it_helps_only_a_car_that_stands_while_the_driver_wants_to_go_on():
    sim = assisted(hall(10.0), x=10.0 - FRONT - 0.1, recovery={"wait": 0.5})
    hold(sim, 1.0, 0.0)
    assert not advice(sim).acting  # nobody wants to go anywhere
    hold(sim, 0.5, 1.0)
    assert not advice(sim).acting  # not long enough
    hold(sim, 0.4, 1.0)
    assert advice(sim).acting


@pytest.mark.parametrize("asked", [0.0, -1.0])
def test_letting_go_or_reversing_by_hand_ends_it_at_once(asked):
    sim = crash(hall(10.0))
    hold(sim, 0.2, 2.0)
    assert advice(sim).acting
    hold(sim, 0.04, asked)
    assert not advice(sim).acting
    assert sim.runtime.read("command").value.speed == asked


def test_with_a_way_forward_it_leaves_the_driver_more_time():
    # Braking holds the car before a corner. To the left, the way is free.
    track = hall(20.0, 4.0, [(5.0, 5.3, -2.0, -0.1)])
    sim = assisted(track, x=4.0, recovery={}, brake_assist={})
    hold(sim, 1.2, 1.0)
    assert sim.state.speed == pytest.approx(0.0, abs=0.02)
    assert not advice(sim).acting
    hold(sim, 1.0, 1.0)
    assert advice(sim).acting


# Where it goes


@pytest.mark.parametrize("side", [1, -1])
def test_it_turns_toward_the_biggest_gap(side):
    sim = crash(OPEN[side], y=-side * 0.3)
    back_up(sim)
    turned = -side * math.degrees(sim.state.pose.heading)
    assert turned > 25


def line(start, end, spacing=0.02):
    """Points from one place to another."""
    count = round(math.dist(start, end) / spacing)
    return np.linspace(start, end, count)


@pytest.mark.parametrize("side", [1, -1])
@pytest.mark.parametrize("remembered", [3.0, 1.6])
def test_the_way_it_came_is_not_a_gap(side, remembered):
    # Across a corridor that is open on both sides. The car came from one of them.
    points = np.concatenate([line((0.7, -4), (0.7, 4)), line((-1, -4), (-1, 4))])
    been = line((-0.3, side * remembered), (-0.3, side * 1.0))
    gap = math.degrees(_biggest_gap(points, CAR, been))
    assert gap == pytest.approx(-side * 90, abs=15)


def test_a_driver_who_turned_around_is_turned_back():
    sim = assisted(hall(30.0, 3.4), x=8.0, y=1.4, recovery={})
    hold(sim, 2.0, 1.0)
    while sim.state.pose.heading > math.radians(-115):
        hold(sim, 0.02, 1.0, -CAR.max_steering)
    while not advice(sim).acting:
        hold(sim, 0.02, 1.0)
    before = sim.state.pose.heading
    back_up(sim)
    assert math.degrees(sim.state.pose.heading - before) > 25


def test_only_a_wall_between_makes_a_place_next_to_the_old_way_a_new_one():
    been = line((-4, 0), (-1, 0))
    open_floor, wall = line((-4, 2), (0, 2)), line((-4, 0.6), (-0.8, 0.6))
    assert _leads_back(np.array([-3.0, 1.2]), been, open_floor)
    assert not _leads_back(np.array([-3.0, 1.2]), been, wall)
    assert _leads_back(np.array([-3.0, 0.55]), been, wall)  # on this side of it
    assert not _leads_back(np.array([0.5, 1.2]), been, open_floor)  # not older


@pytest.mark.parametrize("steering", [0.15, -0.15])
def test_opposite_and_back_go_by_how_the_driver_steered(steering):
    for turn, expected in (("opposite", -steering), ("back", steering)):
        sim = crash(hall(10.0, 6.0), at_walls="stop", steering=steering, turn=turn, x=8.5)
        _, angles = back_up(sim, steering=steering)
        assert np.median(angles) == pytest.approx(expected, abs=0.03)


def test_back_returns_the_way_it_came():
    sim = assisted(hall(10.0, 6.0), x=7.0, recovery={"turn": "back", "distance": 1.0})
    sim.runtime.slots["physics"].tune(at_walls="stop")
    way = []
    while not advice(sim).acting:
        way.append(sim.state.pose)
        hold(sim, 0.02, 1.0, 0.2 if sim.state.pose.x > 8.5 else 0.0)
    back_up(sim, steering=0.2)
    then = way[int(np.hypot(*(np.array(way)[:, :2] - sim.state.pose[:2]).T).argmin())]
    assert sim.state.pose == pytest.approx(then, abs=0.06)
    assert way[-1].x - then.x > 0.8


@pytest.mark.parametrize("steering", [0.0, 0.2, -0.2])
def test_straight_keeps_the_direction_it_had_at_the_wall(steering):
    sim = crash(hall(10.0, 6.0), at_walls="stop", steering=steering, turn="straight", x=8.5)
    before = sim.state.pose
    _, angles = back_up(sim, steering=steering)
    after = sim.state.pose
    assert np.allclose(angles, 0.0, atol=1e-9)
    assert after.heading == pytest.approx(before.heading, abs=math.radians(2))
    assert math.dist(after[:2], before[:2]) > 0.45


def test_opposite_without_a_side_looks_for_the_gap():
    sim = crash(OPEN[1], y=-0.3, turn="opposite")
    back_up(sim)
    assert math.degrees(sim.state.pose.heading) < -25


# What is behind


def test_with_something_in_the_way_it_backs_up_at_another_angle():
    # The driver turns right below a block. The opposite leads the tail into it, out of sight.
    steered = []
    for blocks in ((), [(8.9, 10.0, 0.45, 3.0)]):
        track = hall(10.0, 6.0, blocks)
        sim = crash(track, at_walls="stop", x=8.5, turn="opposite", distance=1.2, steering=-0.25)
        contacts, before = sim.state.contacts, sim.state.pose
        steered.append(np.mean(back_up(sim, steering=-0.25)[1]))
        assert sim.state.contacts == contacts
        assert math.dist(sim.state.pose[:2], before[:2]) > 1.0
    assert steered[0] == pytest.approx(0.25, abs=0.02)
    assert steered[1] < 0.15


def test_it_creeps_where_it_does_not_know_what_is_behind():
    slowest, _ = back_up(crash(hall(2.5, 1.2), x=2.5 - FRONT - 0.05))
    assert -0.35 < slowest < -0.25


def test_without_a_way_back_it_says_so():
    sim = assisted(hall(0.6, 0.5), x=0.13, recovery={})
    hold(sim, 2.0, 1.0)
    assert advice(sim).unable == "there is no way back"
    assert not advice(sim).acting


def test_it_remembers_a_wall_that_the_lidar_no_longer_sees():
    pillar = (5.0, 5.3, 0.35, 0.65)
    sim, memory = assisted(hall(20.0, 3.0, [pillar])), Memory()
    remembered = drive_with(sim, memory, 5.0, 1.0)
    walls = sim.state.pose.to_map(memory.hidden(remembered, 3.0))
    near = np.abs(walls - (5.15, 0.5)).max(axis=1) < 0.25
    assert near.sum() > 5
    assert not np.any(np.abs(walls[:, 1]) < HALF)  # nothing where the car has been
    live = sim.state.pose.to_map(remembered.points)
    assert not np.any(np.abs(live - (5.15, 0.5)).max(axis=1) < 0.25)


def drive_with(sim, memory, seconds, speed, steering=0.0):
    """Drive, and let a memory take in what an assist would be told."""
    for _ in range(round(seconds / 0.02)):
        hold(sim, 0.02, speed, steering)
        read = lambda topic: sim.runtime.read(topic).value  # noqa: E731
        scan, state = read("scan"), read("true_state")
        hit = scan.ranges < scan.max_range
        ranges, angles = scan.ranges[hit], scan.angles[hit]
        points = np.stack(
            [CAR.lidar_forward + ranges * np.cos(angles), ranges * np.sin(angles)], axis=1
        )
        now = Situation(
            points, read("odometry"), read("asked"), steering, CAR, sim.runtime.now, state.pose,
            sim.track,
        )  # fmt: skip
        memory.update(now)
    return now


def situation(now, x=0.0, steering=0.0, speed=1.0, track=None):
    points = np.array([[2.0, 0.0]])
    motion, asked = Odometry(speed, 0.0), DriveCommand(speed, 0.0)
    return Situation(points, motion, asked, steering, CAR, now, Pose(x, 0.0, 0.0), track)


def test_it_knows_the_way_it_drove_and_unwinds_it_going_back():
    memory = Memory()
    for i in range(101):  # 1 m, with the wheels turned more and more
        memory.update(situation(i * 0.01, i * 0.01, steering=i * 0.001))
    assert memory.driven == pytest.approx(1.0)
    assert memory.steering() == pytest.approx(0.1, abs=0.003)
    assert memory.steering(0.5) == pytest.approx(0.075, abs=0.003)
    assert memory.knows(0.9)
    assert not memory.knows(1.1)
    assert memory.way(0.4)[0] == pytest.approx([-1.0, 0.0], abs=0.03)
    assert memory.way(0.4)[-1] == pytest.approx([-0.4, 0.0], abs=0.03)
    for i in range(50):
        memory.update(situation(1.01 + i * 0.01, 0.99 - i * 0.01, steering=0.4, speed=-1.0))
    assert memory.steering() == pytest.approx(0.05, abs=0.003)


def test_where_the_car_has_been_there_is_no_wall():
    memory = Memory()
    for i in range(201):  # a hit stays 2 m ahead of the car, which then drives over the old ones
        now = situation(i * 0.02, i * 0.02)
        memory.update(now)
    remembered = memory.place.to_map(memory.hidden(now, 9.0))
    assert len(remembered) == 0


@pytest.mark.parametrize("why", ["carried", "other track", "long ago"])
def test_it_forgets_when_the_car_is_elsewhere(why):
    memory = Memory()
    for i in range(101):
        memory.update(situation(i * 0.01, i * 0.01))
    after = {
        "carried": situation(1.01, 5.0),
        "other track": situation(1.01, 1.01, track=hall(2.0)),
        "long ago": situation(3.0, 1.01),
    }
    memory.update(after[why])
    assert memory.driven == 0.0
    assert len(memory.way(0.0)) == 0


# With the others


@pytest.mark.parametrize("seed", [3, 5])
def test_all_assists_together_bring_a_driver_who_never_steers_around(seed):
    track = generate(TrackOptions(seed=seed, width=1.2))
    sim = assisted(track, steer_assist={}, brake_assist={}, recovery={})
    driven = 0.0
    for _ in range(100):
        hold(sim, 0.1, 3.0)
        driven += sim.state.speed * 0.1
    assert sim.state.contacts == 0
    assert driven > 12.0
