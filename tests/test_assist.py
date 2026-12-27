import math

import numpy as np
import pytest

from pyssarv.assist import Situation, hits
from pyssarv.assist.arcs import free_distances, lane
from pyssarv.assist.braking import BRAKING
from pyssarv.car_specs import CarSpecs
from pyssarv.maps import Track, TrackOptions, generate
from pyssarv.messages import DriveCommand, Odometry, Pose, Scan
from pyssarv.sim import PHYSICS, Simulation

CAR = CarSpecs()
FRONT, REAR, HALF = CAR.corners()[0, 0], CAR.corners()[1, 0], CAR.width / 2
EVERY_METHOD = pytest.mark.parametrize("method", BRAKING.names())


# How far the car can go along a curve


def first_touch(points, curve, step=0.004, far=3.0):
    """The same as `free_distances`, by moving the car along the curve bit by bit."""
    gone = np.arange(0.0, far, step)
    turned = curve * gone
    x = np.sin(turned) / curve if curve else gone
    y = (1 - np.cos(turned)) / curve if curve else 0 * gone
    dx, dy = points[:, :1] - x, points[:, 1:] - y
    ahead = np.cos(turned) * dx + np.sin(turned) * dy
    beside = np.cos(turned) * dy - np.sin(turned) * dx
    inside = (ahead > REAR) & (ahead < FRONT) & (np.abs(beside) < HALF)
    touching = np.flatnonzero(inside.any(axis=0))
    return gone[touching[0]] if touching.size else math.inf


def test_the_free_distance_is_where_the_moving_car_first_touches(backend):
    random = np.random.default_rng(0)
    compared = 0
    for _ in range(100):
        points = random.uniform(-2.5, 2.5, (random.integers(1, 10), 2))
        curves = np.append(random.uniform(-1.35, 1.35, 3), 0.0)
        rooms, touched = free_distances(points, curves, FRONT, REAR, HALF, HALF)
        for curve, room, row in zip(curves, rooms, touched, strict=True):
            expected = first_touch(points, curve)
            if min(room, expected) < 2.9:
                compared += 1
                assert room == pytest.approx(expected, abs=0.01)
                assert first_touch(points[[row]], curve) == expected
    assert compared > 50


def test_nothing_in_the_way_is_an_endless_distance(backend):
    for points in (np.zeros((0, 2)), np.array([[-1.0, 0.0], [2.0, 0.5]])):
        rooms, touched = free_distances(points, np.zeros(1), FRONT, REAR, HALF, HALF)
        assert (rooms[0], touched[0]) == (math.inf, -1)


def test_the_lane_is_what_the_front_of_the_car_sweeps():
    straight = lane(0.0, FRONT, 1.0, HALF)
    assert (straight.min(axis=0), straight.max(axis=0)) == (
        pytest.approx([FRONT, -HALF]),
        pytest.approx([FRONT + 1.0, HALF]),
    )
    # A quarter turn to the left on a radius of 1 m ends facing left, with the front ahead of it.
    around = lane(1.0, FRONT, math.pi / 2, HALF)
    assert around[16] == pytest.approx([1.0 - HALF, 1.0 + FRONT])


# What an assist reads


def test_old_hits_are_moved_by_how_far_the_car_drove_since():
    scan = Scan(np.array([2.0, 30.0, 2.0]), 0.0, math.pi / 4, 30.0)
    still = hits(scan, CAR, Odometry(0.0, 0.0), 0.02)
    assert still == pytest.approx(np.array([[CAR.lidar_forward + 2.0, 0.0], [0.27, 2.0]]))
    moved = hits(scan, CAR, Odometry(5.0, 0.0), 0.02)
    assert moved == pytest.approx(still - [0.1, 0.0])
    turned = hits(scan, CAR, Odometry(0.0, 1.0), 0.02)
    assert np.degrees(np.arctan2(turned[0, 1], turned[0, 0])) == pytest.approx(-0.02 * 57.3, 0.01)


# Braking


def hall(length=30.0, width=3.0):
    """A straight hall that ends at a wall, `length` meters from 0."""
    free = np.zeros((round(width / 0.05) + 2, round(length / 0.05) + 2), dtype=bool)
    free[1:-1, 1:-1] = True
    return Track("hall", free, 0.05, Pose(-0.05, -width / 2 - 0.05, 0.0))


def simulation(track, method="path", physics="single_track", x=2.0, **values):
    sim = Simulation(track, physics=physics)
    sim.runtime.slots["brake_assist"].switch(method)
    sim.runtime.slots["brake_assist"].tune(**({"mode": "on"} | values))
    sim.runtime.advance(0.02)
    if track.name == "hall":
        sim.place(Pose(x, 0.0, 0.0))
        sim.runtime.advance(0.02)
    return sim


def hold(sim, seconds, speed, steering=0.0):
    """Drive with the same command for a while. Returns the fastest speed and that at a wall."""
    fastest = crash = 0.0
    for _ in range(round(seconds / 0.02)):
        before = sim.state.speed
        sim.command(DriveCommand(speed, steering))
        sim.runtime.advance(0.02)
        fastest = max(fastest, sim.state.speed)
        if sim.state.contacts and not crash:
            crash = before
    return fastest, crash


def room_ahead(sim):
    return 30.0 - sim.state.pose.x - FRONT


def follow_the_middle(sim, speed, seconds):
    """Drive along the middle of a generated track. Returns the share of time braking acts."""
    line, acting, steps = sim.track.centerline[:, :2], 0, round(seconds / 0.02)
    for _ in range(steps):
        pose = sim.state.pose
        nearest = int(np.hypot(*(line - pose[:2]).T).argmin())
        spacing = np.hypot(*(line[nearest] - line[nearest - 1]))
        target = line[(nearest + round(0.9 / spacing)) % len(line)] - pose[:2]
        toward = math.atan2(target[1], target[0]) - pose.heading
        bend = 2 * math.sin(toward) / np.hypot(*target)
        sim.command(DriveCommand(speed, math.atan(CAR.wheelbase * bend)))
        sim.runtime.advance(0.02)
        acting += sim.runtime.read("brake_assist").value.acting
    return acting / steps


@EVERY_METHOD
@pytest.mark.parametrize("physics", PHYSICS.names())
@pytest.mark.parametrize("speed", [1.5, 3.0, 8.0])
def test_the_car_stops_before_a_wall_whoever_holds_the_throttle(method, physics, speed):
    sim = simulation(hall(width=1.2), method, physics, x=20.0 if speed < 5 else 10.0)
    fastest, _ = hold(sim, 7.5 if speed < 3 else 5.0, speed)
    assert fastest == pytest.approx(speed, abs=0.05)
    assert sim.state.contacts == 0
    assert sim.state.speed == pytest.approx(0.0, abs=0.02)
    assert 0.1 < room_ahead(sim) < 0.25


@pytest.mark.parametrize("width", [1.2, 2.0])
def test_watching_the_curve_does_not_brake_on_a_clean_drive(width):
    track = generate(TrackOptions(seed=3, width=width))
    sim = simulation(track, "path")
    assert follow_the_middle(sim, 2.5, 8.0) == 0.0
    assert sim.state.contacts == 0


def ittc_limit(points, speed=3.0, **params):
    method = BRAKING.create("ittc", BRAKING.get("ittc").Params(**params))
    now = Situation(np.array(points), Odometry(speed, 0.0), DriveCommand(9.0, 0.0), 0.0)
    return method.advise(now)[0]


def test_time_to_collision_uses_the_share_of_the_speed_along_each_beam():
    ahead, beside, speed = 0.6, 0.35, 2.0
    limit = ittc_limit([[CAR.lidar_forward + ahead, beside]], speed, side_margin=1.0)
    beam = math.hypot(ahead, beside)
    share = ahead / beam
    left = beam - HALF / (beside / beam)  # with the margin, it leaves the car at its side
    after_reacting = left - speed * share * 0.15
    assert limit.fastest * share == pytest.approx(
        math.sqrt(2 * 0.8 * CAR.max_braking * after_reacting)
    )
    fixed = ittc_limit([[CAR.lidar_forward + ahead, beside]], side_margin=1.0, brake_below=0.5)
    left = beam - (FRONT - CAR.lidar_forward) / share  # and without, at its front
    assert fixed.fastest * share == pytest.approx(left / 0.5)


def test_time_to_collision_leaves_out_what_the_car_passes():
    ahead, beside = CAR.lidar_forward + 0.5, HALF + 0.12
    for side in (beside, -beside):
        assert ittc_limit([[ahead, side]]).fastest == math.inf
        assert ittc_limit([[ahead, side]], side_margin=0.15).fastest < 3.0
    assert ittc_limit([[0.3, 0.0], [-1.0, 0.0]]).fastest == math.inf  # over or behind the car


def test_time_to_collision_brakes_in_bends_but_not_for_walls_beside_the_car():
    straight = simulation(hall(width=0.8), "ittc")
    hold(straight, 2.0, 3.0)
    assert straight.state.speed == pytest.approx(3.0, abs=0.05)
    assert not straight.runtime.read("brake_assist").value.acting
    straight.runtime.slots["brake_assist"].tune(side_margin=0.5)
    hold(straight, 1.0, 3.0)
    assert straight.state.speed < 2.0

    bends = simulation(generate(TrackOptions(seed=3, width=1.2)), "ittc")
    assert 0.05 < follow_the_middle(bends, 3.0, 8.0) < 0.5


def test_a_limit_is_only_called_braking_when_it_slows_the_car_down():
    sim = simulation(hall(), x=29.0 - FRONT)
    advice = lambda: sim.runtime.read("brake_assist").value  # noqa: E731
    hold(sim, 0.1, 4.0)
    assert advice().acting
    assert advice().doing == "limiting speed"  # still getting faster
    hold(sim, 3.0, 4.0)
    assert sim.state.speed == pytest.approx(0.0, abs=0.02)
    assert advice().doing == "braking"  # holds it


@EVERY_METHOD
def test_a_car_that_was_stopped_can_reverse_and_steer_away(method):
    sim = simulation(hall(), method, x=27.0)
    hold(sim, 3.0, 3.0)
    assert sim.state.speed == pytest.approx(0.0, abs=0.02)
    assert sim.runtime.read("control").value.helping == ("brake_assist",)
    hold(sim, 0.7, -1.5)
    assert room_ahead(sim) > 0.8
    assert sim.runtime.read("control").value.helping == ()
    hold(sim, 1.5, 1.5, CAR.max_steering)
    assert sim.state.pose.heading > math.radians(60)
    assert sim.state.contacts == 0


def test_a_car_that_leans_on_a_wall_can_drive_off_along_it():
    sim = simulation(hall())
    sim.place(Pose(5.0, -1.5 + HALF + 0.01, 0.0))  # 1 cm from the wall on its right
    hold(sim, 1.0, 2.0, 0.1)
    assert 5.3 < sim.state.pose.x < 5.6  # slowly while it is close
    hold(sim, 1.0, 2.0)
    assert sim.state.speed == pytest.approx(2.0, abs=0.05)
    assert sim.state.contacts == 0


def test_weaker_braking_softens_a_crash():
    crashes = []
    for strength in (0, 50, 100):
        sim = simulation(hall(), strength=strength, x=20.0)
        crashes.append(hold(sim, 5.0, 4.0)[1])
    assert crashes[0] == pytest.approx(4.0, abs=0.05)
    assert 1.5 < crashes[1] < 2.6
    assert crashes[2] == 0.0


def test_showing_leaves_the_car_alone():
    paths = []
    for mode in ("off", "show"):
        sim = simulation(hall(), mode=mode, x=25.0)
        hold(sim, 2.5, 3.0, 0.05)
        paths.append(sim.state)
        control = sim.runtime.read("control").value
        assert control.helping == ()
        assert control.showing == (("brake_assist",) if mode == "show" else ())
        assert bool(sim.runtime.read("draw_brake_assist").value.shapes) == (mode == "show")
    assert paths[0] == paths[1]


def test_switching_the_method_keeps_what_was_set_for_every_method():
    sim = simulation(hall(), mode="on", strength=60, priority=8, margin=0.4)
    slot = sim.runtime.slots["brake_assist"]
    slot.switch("ittc")
    sim.runtime.advance(0.02)
    now = slot.params
    assert (now.mode, now.strength, now.priority, now.margin) == ("on", 60, 8, 0.15)


def test_an_assist_that_fails_no_longer_counts(monkeypatch):
    sim = simulation(hall(), x=27.0)
    hold(sim, 3.0, 3.0)
    assert sim.state.speed == pytest.approx(0.0, abs=0.02)

    def fail(*_):
        raise RuntimeError("no idea")

    monkeypatch.setattr(sim.runtime.slots["brake_assist"].current, "advise", fail)
    hold(sim, 1.0, 1.0)
    assert sim.state.contacts == 1
    assert sim.runtime.read("control").value.helping == ()
    states = {status.slot: status.state for status in sim.runtime.status()}
    assert states["brake_assist"] == "failed"
    assert states["control"] != "failed"
