import math
import time
from pathlib import Path

import numpy as np
import pytest

from pyssarv.car_specs import CarSpecs
from pyssarv.control import Control
from pyssarv.core import Inputs, ModuleParams
from pyssarv.maps import MapError, MapFolder, Track, TrackOptions, generate
from pyssarv.messages import CarState, DriveCommand, ManualInput, Pose
from pyssarv.sim import PHYSICS, Lidar, Simulation
from pyssarv.sim.physics import Motion
from pyssarv.sim.raycast import cast

MAPS = Path(__file__).parents[1] / "maps"
CAR = CarSpecs()


def room(width=20.0, height=20.0, resolution=0.05, heading=0.0):
    """An empty room with its lower left inside corner at 0, 0."""
    free = np.zeros((round(height / resolution) + 2, round(width / resolution) + 2), dtype=bool)
    free[1:-1, 1:-1] = True
    c, s = math.cos(heading), math.sin(heading)
    corner = Pose(-resolution * (c - s), -resolution * (s + c), heading)
    return Track("room", free, resolution, corner)


def drive(sim, seconds, throttle=0.0, steering=0.0, source="keyboard"):
    for _ in range(round(seconds / 0.05)):
        sim.drive(source, ManualInput(throttle, steering, True))
        sim.runtime.advance(0.05)
    return sim.state


# LiDAR


def test_distances_in_a_room_are_exact(backend):
    angles = np.radians([0.0, 90.0, 180.0, -90.0, 45.0, 30.0])
    ranges = cast(room(), Pose(5.0, 8.0, 0.0), angles, 30.0)
    expected = [15.0, 12.0, 5.0, 8.0, 12.0 * math.sqrt(2), 15.0 / math.cos(math.radians(30))]
    assert ranges == pytest.approx(expected, abs=1e-3)
    assert cast(room(), Pose(5.0, 8.0, 0.0), angles, 6.0).max() == 6.0


def test_distances_on_a_turned_map(backend):
    turned = room(heading=0.5)
    start = Pose(*Pose(0.0, 0.0, 0.5).to_map(np.array([5.0, 8.0])), 0.0)
    ranges = cast(turned, start, np.radians([0.0, 90.0]) + 0.5, 30.0)
    assert ranges == pytest.approx([15.0, 12.0], abs=1e-3)


def test_a_beam_from_inside_a_wall_or_off_the_map_is_zero(backend):
    for start in (Pose(-0.02, 5.0, 0.0), Pose(-50.0, 5.0, 0.0)):
        assert cast(room(), start, np.array([0.0, 1.0]), 30.0).tolist() == [0.0, 0.0]


def test_rays_are_free_up_to_the_wall_they_hit_on_a_real_map(backend):
    track = MapFolder(MAPS).load("ICRA_2025")
    angles = np.linspace(-math.pi, math.pi, 60)
    toward = np.stack([np.cos(angles), np.sin(angles)], axis=1)
    ranges = cast(track, track.start, angles, 20.0)
    steps = np.arange(0.0, 20.0, 0.002)
    free = track.is_free(toward[:, None] * steps[None, :, None] + track.start[:2])
    assert free[steps < ranges[:, None] - 1e-6].all()
    assert not track.is_free(toward * (ranges[:, None] + 1e-6) + track.start[:2]).any()


def state_at(pose):
    return CarState(pose, 0.0, 0.0, 0.0, 0.0, 0.0, False, 0)


def test_a_scan_starts_at_the_lidar_and_covers_its_field_of_view(backend):
    lidar = Lidar(Lidar.Params(noise=0.0, beams=271))
    inputs = Inputs.of(
        car_specs=CAR, true_state=state_at(Pose(5.0, 8.0, math.pi / 2)), track=room()
    )
    written = lidar.step(inputs, 0.0)
    scan = written["scan"]
    edge = math.radians(135)
    assert (scan.first_angle, scan.angles[-1]) == pytest.approx((-edge, edge))
    ways = (0, -math.pi / 2, math.pi / 2)
    forward, right, left = (int(np.argmin(abs(scan.angles - way))) for way in ways)
    assert scan.ranges[[forward, right, left]] == pytest.approx([12.0 - 0.27, 15.0, 5.0], abs=1e-3)
    hits = written["draw_lidar"].shapes[0].points
    assert hits[forward] == pytest.approx([5.0, 20.0], abs=1e-3)


def test_every_hit_is_colored_by_its_distance(backend):
    lidar = Lidar(Lidar.Params(max_range=10.0, color_far=6.0))
    at = Pose(5.0, 8.0, 0.0)
    written = lidar.step(Inputs.of(car_specs=CAR, true_state=state_at(at), track=room()), 0.0)
    (shape,) = written["draw_lidar"].shapes
    away = np.linalg.norm(shape.points - at.to_map(np.array([CAR.lidar_forward, 0.0])), axis=1)
    assert shape.color.values == pytest.approx(away)
    assert 0 < len(away) < len(written["scan"].ranges)  # some beams reach no wall
    assert (shape.color.high, shape.color.unit) == (6.0, "m")


def test_noise_repeats_with_the_seed(backend):
    inputs = Inputs.of(car_specs=CAR, true_state=state_at(Pose(5.0, 8.0, 0.0)), track=room())

    def scan(seed, noise=0.05):
        return Lidar(Lidar.Params(seed=seed, noise=noise)).step(inputs, 0.0)["scan"].ranges

    assert (scan(1) == scan(1)).all()
    assert not (scan(1) == scan(2)).all()
    assert np.std(scan(1) - scan(1, noise=0.0)) == pytest.approx(0.05, rel=0.1)


# Physics models


def settle(name, speed, steering, seconds=3.0, **params):
    """Drive with fixed steering until nothing changes, and return the motion."""
    model = PHYSICS.create(name)
    model.params = model.params.changed(params)
    motion = Motion(0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    for _ in range(round(seconds / 0.005)):
        push = max(-8.0, min(5.0, 8.0 * (speed - motion.forward)))
        motion = model.move(motion, steering, push, CAR, 0.005)
    return motion


@pytest.mark.parametrize("name", PHYSICS.names())
@pytest.mark.parametrize("speed", [1.0, -1.0])
def test_every_model_turns_the_circle_its_wheelbase_gives_when_slow(name, speed):
    motion = settle(name, speed, 0.3)
    radius = CAR.wheelbase / math.tan(0.3)
    assert motion.forward / motion.yaw_rate == pytest.approx(radius, rel=0.06)


@pytest.mark.parametrize("name", PHYSICS.names())
def test_every_model_goes_straight_and_stands_still(name):
    motion = settle(name, 4.0, 0.0)
    assert (motion.forward, motion.y, motion.heading) == pytest.approx((4.0, 0.0, 0.0), abs=1e-3)
    assert settle(name, 0.0, 0.4) == pytest.approx((0.0,) * 6)


@pytest.mark.parametrize("grip", [0.3, 0.9])
def test_tires_limit_cornering_to_their_grip(grip):
    motion = settle("single_track", 5.0, 0.35, grip=grip)
    sideways = abs(motion.forward * motion.yaw_rate)
    assert sideways < grip * 9.81 * 1.02
    assert abs(motion.side) > 0.2
    kinematic = settle("kinematic", 5.0, 0.35)
    assert kinematic.side == 0.0
    assert kinematic.forward * kinematic.yaw_rate > 2 * sideways


# Who drives


def command(control=None, now=0.0, age=0.0, **inputs):
    everything = {
        "car_specs": CAR,
        "hold": False,
        "gamepad": ManualInput(),
        "keyboard": ManualInput(),
    }
    given = Inputs.of(now - age, **(everything | inputs))
    given._now = now
    written = (control or Control()).step(given, now)
    return written["command"], written["control"]


def test_the_gamepad_wins_over_the_keyboard():
    keyboard, gamepad = ManualInput(1.0, 1.0, True), ManualInput(-0.5, 0.0, True)
    asked, by = command(keyboard=keyboard)
    assert (asked.speed, by.source) == (3.0, "keyboard")
    assert asked.steering == pytest.approx(0.7 * CAR.max_steering)
    asked, by = command(keyboard=keyboard, gamepad=gamepad)
    assert (asked.speed, by.source) == (-0.75, "gamepad")


def test_the_car_stops_when_nobody_drives_or_the_input_is_old():
    keyboard = ManualInput(1.0, 0.0, True)
    assert command(keyboard=keyboard, now=5.0, age=0.2)[0].speed == 3.0
    assert command(keyboard=keyboard, now=5.0, age=0.3) == command()
    assert command()[0] == DriveCommand(0.0, 0.0)
    assert command()[1].source == "none"


def test_holding_stops_the_car_whoever_drives():
    asked, by = command(keyboard=ManualInput(1.0, 1.0, True), hold=True)
    assert asked == DriveCommand(0.0, 0.0)
    assert by.held


# Everything together


@pytest.fixture(params=PHYSICS.names())
def sim(request, tmp_path):
    simulation = Simulation(room(), maps=tmp_path, physics=request.param)
    simulation.place(Pose(3.0, 10.0, 0.0))
    simulation.runtime.advance(0.05)
    return simulation


def test_the_car_drives_turns_and_stops(sim):
    state = drive(sim, 1.5, throttle=1.0)
    assert state.speed == pytest.approx(3.0, abs=0.1)
    assert state.pose.x > 5.0
    state = drive(sim, 0.5, throttle=1.0, steering=1.0)
    assert state.pose.heading > 0.3  # left is positive
    sim.runtime.advance(1.5)  # nobody repeats the command, so it goes stale
    assert sim.state.speed == pytest.approx(0.0, abs=0.01)


def test_a_wall_stops_the_car_and_it_can_reverse_away(sim):
    state = drive(sim, 7.0, throttle=1.0)
    front = state.pose.x + CAR.corners()[0, 0]
    assert front == pytest.approx(20.0, abs=0.06)
    assert state.touching
    assert state.contacts == 1
    state = drive(sim, 1.0, throttle=-1.0)
    assert state.pose.x < 20.0 - 1.0
    assert not state.touching


def test_the_model_changes_while_driving(sim):
    before = drive(sim, 1.5, throttle=1.0)
    other = next(name for name in PHYSICS.names() if name != sim.runtime.slots["physics"].entry)
    sim.runtime.slots["physics"].switch(other)
    after = drive(sim, 0.05, throttle=1.0)
    assert sim.runtime.slots["physics"].entry == other
    assert after.speed == pytest.approx(before.speed, abs=0.1)
    assert 0.0 < after.pose.x - before.pose.x < 0.3


def test_a_new_track_puts_the_car_at_its_start(sim):
    drive(sim, 1.0, throttle=1.0)
    sim.drive("keyboard", ManualInput())
    track = sim.generate_map(TrackOptions(seed=5), save_as="five")
    sim.runtime.advance(0.05)
    assert tuple(sim.state.pose) == pytest.approx(track.start)
    assert sim.maps.names() == ["five"]
    for _ in range(2):  # a second reset to the same place works too
        drive(sim, 0.5, throttle=1.0)
        assert math.dist(sim.state.pose[:2], track.start[:2]) > 0.3
        sim.drive("keyboard", ManualInput())
        sim.reset()
        sim.runtime.advance(0.02)
        assert tuple(sim.state.pose) == pytest.approx(track.start)


def test_the_start_can_be_moved_to_the_car_and_is_saved(sim):
    sim.generate_map(TrackOptions(seed=5), save_as="five")
    pose = drive(sim, 1.0, throttle=0.5).pose
    sim.start_here()
    sim.runtime.advance(0.02)
    start = sim.maps.load("five").start
    assert math.dist(start[:2], pose[:2]) < 0.5
    assert start.heading == pytest.approx(pose.heading, abs=1e-3)
    assert tuple(sim.state.pose) == pytest.approx(start, abs=0.05)


def test_the_car_is_not_placed_in_a_wall(sim):
    before = sim.state.pose
    with pytest.raises(MapError, match="does not fit"):
        sim.place(Pose(0.05, 10.0, 0.0))
    sim.runtime.advance(0.05)
    assert sim.state.pose == before


def test_a_change_shows_while_time_is_frozen(sim):
    with sim.runtime:
        sim.runtime.set_speed(0.0)
        time.sleep(0.05)  # lets a step that already began finish
        now, scans = sim.runtime.now, sim.runtime.read("scan").count
        sim.place(Pose(6.0, 6.0, 1.0))
        assert sim.state.pose == Pose(6.0, 6.0, 1.0)
        assert sim.runtime.read("scan").count == scans + 1
        assert sim.runtime.now == now


def test_the_same_inputs_give_the_same_run(backend):
    def run():
        sim = Simulation(generate(TrackOptions(seed=2)), physics="single_track")
        drive(sim, 2.0, throttle=1.0, steering=0.2)
        return sim.state, sim.runtime.read("scan").value.ranges

    (state, ranges), (again, ranges_again) = run(), run()
    assert state == again
    assert (ranges == ranges_again).all()


def test_a_crash_in_the_control_stops_the_car(sim, monkeypatch):
    drive(sim, 1.0, throttle=1.0)

    def fail(self, inputs, now):
        raise RuntimeError("no idea")

    monkeypatch.setattr(Control, "step", fail)
    drive(sim, 2.0, throttle=1.0)
    failed = {status.slot: status.state for status in sim.runtime.status()}
    assert failed["control"] == "failed"
    assert sim.state.speed == pytest.approx(0.0, abs=0.01)


def test_params_of_every_module_have_help(sim):
    for slot in sim.runtime.slots.values():
        for name in slot.family.names():
            params = slot.family.get(name).Params
            assert issubclass(params, ModuleParams)
            assert all(field.description for field in params.model_fields.values())
