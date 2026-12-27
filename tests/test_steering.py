import math

import numpy as np
import pytest

from driving import CAR, FRONT, HALF, REAR, assisted, follow_the_middle, hall, hold
from pyssarv.assist import Situation
from pyssarv.assist.arcs import free_distances
from pyssarv.assist.steering import STEERING
from pyssarv.maps import TrackOptions, generate
from pyssarv.messages import DriveCommand, Odometry, Pose

EVERY_METHOD = pytest.mark.parametrize("method", STEERING.names())
FAR = np.array([[20.0, 0.0]])


def advice(points=FAR, speed=2.0, steering=0.0, asked=None, method="walls", **more):
    """What a method says to a driver who asks for a speed and an angle."""
    here = {key: more.pop(key) for key in ("pose", "track") if key in more}
    asked = DriveCommand(speed if asked is None else asked, steering)
    now = Situation(np.asarray(points), Odometry(speed, 0.0), asked, steering, CAR, **here)
    return STEERING.create(method, STEERING.get(method).Params(**more)).advise(now)[0]


def wall(x, right, left, spacing=0.02):
    """Hits on a wall across the way, from one side to the other."""
    y = np.arange(right, left, spacing)
    return np.stack([np.full(y.size, x), y], axis=1)


# Away from walls


def test_the_driver_is_left_alone_while_the_way_is_free():
    assert not advice().acting
    assert not advice(wall(1.6, -1.0, 1.0)).acting  # farther than 0.5 s at 2 m/s
    assert not advice(wall(1.3, 0.5, 1.5)).acting  # beside the way
    assert advice(wall(1.3, 0.5, 1.5), steering=0.2).acting  # and now in it


def test_it_takes_the_free_angle_closest_to_the_one_asked_for():
    points = wall(1.2, -1.5, 0.05)
    straight, right = advice(points), advice(points, steering=-0.05)
    assert straight.acting
    assert straight.doing == "steering left"
    assert straight.steering == pytest.approx(right.steering)
    side = HALF + 0.15
    curves = np.tan([straight.steering, straight.steering - 0.03]) / CAR.wheelbase
    rooms = free_distances(points - [0.1, 0.0], curves, FRONT, REAR, side, side)[0]
    assert rooms[0] >= 1.0 > rooms[1]


def test_with_no_free_angle_it_takes_the_one_that_goes_on_for_longest():
    points = np.concatenate([wall(1.0, -3.0, -0.15), wall(1.35, -0.15, 3.0)])
    for side in (1, -1):
        one = advice(points * [1, side], cornering=3.0)  # too wide to turn around
        curve = np.array([math.tan(one.steering) / CAR.wheelbase])
        edge = HALF + 0.14
        room = free_distances(points * [1, side] - [0.1, 0.0], curve, FRONT, REAR, edge, edge)[0]
        assert side * one.steering > 0.05
        assert 0.7 < room[0] < 1.0  # and straight ahead it is 0.46


def test_closer_than_the_distance_it_steers_away_a_little():
    beside = np.stack([np.linspace(-0.5, 3.0, 100), np.full(100, HALF + 0.05)], axis=1)
    assert -0.15 < advice(beside, steering=0.3).steering < -0.05
    assert not advice(beside, steering=-0.2).acting
    between = np.concatenate([beside, beside * [1, -1]])
    assert not advice(between).acting  # it cannot do better than the middle


@EVERY_METHOD
def test_it_does_not_steer_harder_than_the_floor_allows(method):
    random, track, hardest = np.random.default_rng(0), generate(TrackOptions(seed=3)), 0.0
    for _ in range(50):
        points, speed = random.uniform([0.5, -1.5], [3.0, 1.5], (15, 2)), random.uniform(3.0, 6.0)
        x, y, heading = track.start
        here = {"track": track, "pose": Pose(x, y, heading + random.uniform(-1, 1))}
        one = advice(points, speed, method=method, distance=0.1, cornering=3.0, **here)
        if one.acting:
            hardest = max(hardest, speed**2 * abs(math.tan(one.steering)) / CAR.wheelbase)
    assert hardest == pytest.approx(3.0)


def test_it_does_not_help_to_reverse_or_a_car_that_was_let_go():
    points = wall(1.0, -1.0, 0.1)
    assert advice(points, speed=0.0, asked=1.0).acting
    assert not advice(points, speed=0.0, asked=0.0).acting
    assert not advice(points, speed=1.0, asked=-1.0).acting
    assert not advice(points, speed=-1.0, asked=1.0).acting


def test_a_driver_who_steers_into_a_wall_drives_along_it():
    for side, speed, steering in ((1, 1.0, 0.3), (-1, 2.0, 0.03), (1, 3.0, 0.1)):
        sim = assisted(hall(), steer_assist={})
        hold(sim, 24 / speed, speed, side * steering)
        assert sim.state.contacts == 0
        assert sim.state.pose.x > 24.0
        assert abs(sim.state.pose.heading) < 0.15
        assert 0.1 < 1.5 - HALF - side * sim.state.pose.y < 0.25


# Either method


@EVERY_METHOD
def test_a_driver_who_swings_from_side_to_side_no_longer_hits_the_walls(method):
    contacts = []
    for mode in ("off", "on"):
        track = generate(TrackOptions(seed=5, width=1.2))
        sim = assisted(track, steer_assist={"method": method, "mode": mode})
        follow_the_middle(sim, 2.5, 8.0, "steer_assist", wobble=0.35)
        contacts.append(sim.state.contacts)
    assert contacts[0] > 2
    assert contacts[1] == 0


@EVERY_METHOD
def test_a_driver_who_does_well_is_left_alone(method):
    sim = assisted(generate(TrackOptions(seed=3)), steer_assist={"method": method})
    assert follow_the_middle(sim, 2.5, 8.0, "steer_assist") < 0.05
    assert sim.state.contacts == 0


# Back to a line


def off_the_line(sim, seconds, speed, steering=0.0):
    """Hold a command. Returns the farthest the car gets from the middle of the track."""
    farthest = 0.0
    for _ in range(round(seconds / 0.1)):
        hold(sim, 0.1, speed, steering)
        away = np.hypot(*(sim.track.centerline[:, :2] - sim.state.pose[:2]).T).min()
        farthest = max(farthest, float(away))
    return farthest


@pytest.mark.parametrize("turned", [0.0, math.pi])
def test_at_no_distance_it_follows_the_line_by_itself_either_way_around(turned):
    sim = assisted(generate(TrackOptions(seed=3)), steer_assist={"method": "line", "distance": 0.0})
    x, y, heading = sim.track.start
    sim.place(Pose(x, y, heading + turned))
    assert off_the_line(sim, 10.0, 2.0) < 0.15
    assert sim.state.contacts == 0


@pytest.mark.parametrize("distance", [0.2, 0.5])
def test_the_driver_may_go_as_far_from_the_line_as_set(distance):
    track = generate(TrackOptions(seed=3, width=2.5))
    sim = assisted(track, steer_assist={"method": "line", "distance": distance})
    assert distance * 0.8 < off_the_line(sim, 8.0, 1.5, 0.3) < distance + 0.1


def test_without_a_line_or_a_place_it_says_so():
    track = generate(TrackOptions(seed=3))
    assert advice(method="line", track=track, pose=track.start).unable == ""
    assert "does not know where it is" in advice(method="line", track=track).unable
    assert "no line" in advice(method="line", track=hall(), pose=track.start).unable

    sim = assisted(hall(), steer_assist={"method": "line"})
    hold(sim, 0.1, 1.0, 0.2)
    told = sim.runtime.read("steer_assist").value
    assert (told.acting, told.unable) == (False, "this map has no line")
    sim.use_track(track)
    hold(sim, 0.1, 1.0)
    assert sim.runtime.read("steer_assist").value.unable == ""
