import math
import time
from pathlib import Path

import numpy as np
import pytest

from pyssarv.car_specs import CarSpecs
from pyssarv.control import ASSISTS, AUTONOMY, Control, merge
from pyssarv.core import Inputs, ModuleParams
from pyssarv.maps import MapError, MapFolder, Track, TrackOptions, generate, load_track
from pyssarv.messages import Advice, CarState, DriveCommand, ManualInput, Pose
from pyssarv.sim import PHYSICS, Lidar, Simulation, contact
from pyssarv.sim.laps import LapCounter, room_beside
from pyssarv.sim.physics import Motion, fits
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
    return CarState(pose, 0.0, 0.0, 0.0, 0.0, 0.0, False, 0, 0)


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


# Laps


def laps_along(track, places, turned=False):
    """The count after each of these places, given in laps from the start along the centerline."""
    line = track.centerline[:, :2]
    ahead = np.roll(line, -1, axis=0) - np.roll(line, 1, axis=0)
    headings = np.arctan2(ahead[:, 1], ahead[:, 0]) + (math.pi if turned else 0.0)
    poses = [Pose(x, y, heading) for (x, y), heading in zip(line, headings, strict=True)]
    at = round(places[0] * len(poses))
    counter = LapCounter()
    counter.begin(track, poses[at], CAR)
    counts = [counter.count]
    for place in places[1:]:
        to = round(place * len(poses))
        way = 1 if to > at else -1
        for i in range(at, to, way):
            counter.move(poses[i % len(poses)], poses[(i + way) % len(poses)], CAR)
        at = to
        counts.append(counter.count)
    return counts


@pytest.mark.parametrize("seed", [1, 4, 9])
@pytest.mark.parametrize("turned", [False, True])
def test_laps_are_counted_either_way_around(seed, turned):
    track = generate(TrackOptions(seed=seed))
    assert laps_along(track, [0, 0.5, 1.1, 1.9, 2.1, 3.1], turned) == [0, 0, 1, 1, 2, 3]
    assert laps_along(track, [0, -0.5, -1.1, -2.1], turned) == [0, 0, 1, 2]


def test_only_full_laps_from_the_line_count():
    track = generate(TrackOptions(seed=1))
    assert laps_along(track, [0, 0.1, -0.1, 0.1, -0.1, 0.1]) == [0] * 6  # back and forth
    assert laps_along(track, [0, 1.1, 0.9, 1.1, 0.9, 1.9, 2.1]) == [0, 1, 1, 1, 1, 1, 2]
    assert laps_along(track, [0.5, 0.9, 1.1, 1.9, 2.1]) == [0, 0, 0, 0, 1]  # put down elsewhere


def test_the_line_reaches_the_wall_on_each_side():
    left, right = room_beside(room(), Pose(5.0, 4.0, 0.0))
    assert (left, right) == pytest.approx((16.0, 4.0), abs=1e-3)


# Walls

AT_WALLS = pytest.mark.parametrize("at_walls", ["slide", "stop"])
EVERY_MODEL = pytest.mark.parametrize("name", PHYSICS.names())


def states(name, track, start, command, seconds, car=CAR, **params):
    """Every state of a car that starts at `start`, in 10 ms steps."""
    model = PHYSICS.create(name)
    model.params = model.params.changed(params)
    model.take_over({"_track": track, "_motion": start})
    for i in range(round(seconds / 0.01) + 1):
        now = i * 0.01
        inputs = Inputs.of(now, track=track, car_specs=car, placement=None, command=command)
        yield model.step(inputs, now)["true_state"]


def slowest_after_a_graze(name, degrees, **params):
    heading = math.radians(degrees)
    speed = 5.0
    start = Motion(5.0, 1.0, -heading, speed, 0.0, 0.0)
    run = list(states(name, room(), start, DriveCommand(speed, 0.0), 2.0, **params))
    first = next(i for i, state in enumerate(run) if state.touching)
    return min(state.speed for state in run[first:])


@EVERY_MODEL
def test_a_car_that_grazes_a_wall_slides_on(name):
    assert slowest_after_a_graze(name, 10.0) > 3.5
    by_friction = [slowest_after_a_graze(name, 20.0, wall_friction=f) for f in (0.0, 0.3, 1.0)]
    assert by_friction == sorted(by_friction, reverse=True)
    assert by_friction[0] > by_friction[2] + 1.0


@EVERY_MODEL
def test_a_car_can_be_set_to_stop_at_the_first_touch(name):
    assert slowest_after_a_graze(name, 10.0, at_walls="stop") == 0.0


@AT_WALLS
@EVERY_MODEL
@pytest.mark.parametrize(
    ("track", "pose"),
    [
        ("ICRA_2025", Pose(-6.5591, -11.4289, -0.726)),
        ("generated", Pose(10.0831, 6.658, 0.4852)),
    ],
)
def test_a_car_hooked_on_a_rough_wall_can_leave(name, at_walls, track, pose):
    if track == "generated":
        track = generate(TrackOptions(seed=1, width=1.6))
    else:
        track = load_track(MAPS / track / f"{track}.yaml")
    assert abs(contact.depth(track, pose, CAR.outline(0.025))) < 0.02  # it is at a wall

    def leaves(speed, steering):
        start = Motion(*pose, 0.0, 0.0, 0.0)
        run = states(name, track, start, DriveCommand(speed, steering), 1.0, at_walls=at_walls)
        return any(math.dist(state.pose[:2], pose[:2]) > 0.3 for state in run)

    assert any(leaves(v, s * CAR.max_steering) for v in (1.5, -1.5) for s in (-1, 0, 1))


@pytest.mark.parametrize("resolution", [0.05, 0.2])
def test_a_car_that_stops_at_a_wall_is_close_to_it(resolution):
    track, command = room(resolution=resolution), DriveCommand(8.0, 0.0)
    for away in np.arange(1.0, 1.08, 0.01):
        start = Motion(20.0 - away, 10.0, 0.0, 8.0, 0.0, 0.0)
        *_, state = states("kinematic", track, start, command, 0.2, at_walls="stop")
        assert state.touching
        assert 0.0 <= 20.0 - (state.pose.x + CAR.corners()[0, 0]) <= 0.02


def room_with_a_wall(x, thickness):
    free = room().free.copy()
    free[:, round(x / 0.05) + 1 : round((x + thickness) / 0.05) + 1] = False
    return Track("wall", free, 0.05, Pose(-0.05, -0.05, 0.0))


@AT_WALLS
@EVERY_MODEL
def test_no_car_passes_through_a_thin_wall(name, at_walls):
    track = room_with_a_wall(10.0, 0.05)
    car, command = CAR.changed({"max_speed": 20.0}), DriveCommand(20.0, 0.0)
    for degrees in (0.0, 30.0, 60.0):
        for away in np.arange(0.0, 0.1, 0.02):  # the car moves 10 cm in 5 ms
            start = Motion(9.0 - away, 3.0, math.radians(degrees), 20.0, 0.0, 0.0)
            run = list(states(name, track, start, command, 0.15, car, at_walls=at_walls))
            assert any(state.touching for state in run)
            farthest = max(state.pose.to_map(car.corners())[:, 0].max() for state in run)
            assert farthest < 10.0 + 0.02


@AT_WALLS
@pytest.mark.parametrize("thickness", [0.05, 0.25, 1.0])
def test_a_car_made_longer_at_a_wall_can_reverse_out(at_walls, thickness):
    track = room_with_a_wall(10.0, thickness)
    pose = Pose(10.0 - CAR.corners()[0, 0] - 0.01, 10.0, 0.0)
    longer = CAR.changed({"length": 0.9})
    assert fits(track, CAR, pose)
    assert not fits(track, longer, pose)
    start, command = Motion(*pose, 0.0, 0.0, 0.0), DriveCommand(-1.5, 0.0)
    *_, state = states("kinematic", track, start, command, 1.0, longer, at_walls=at_walls)
    assert state.pose.x < pose.x - 0.5
    assert not state.touching


@pytest.mark.parametrize("friction", [0.0, 0.3, 2.0])
def test_a_wall_never_adds_energy(friction):
    ahead, spread = weight = 0.17, 0.12
    track, outline = room(), CAR.outline(0.025)
    rng = np.random.default_rng(0)

    def energy(motion):
        side = motion.side + ahead * motion.yaw_rate
        return motion.forward**2 + side**2 + (spread * motion.yaw_rate) ** 2

    touched = 0
    for _ in range(300):
        heading = rng.uniform(-math.pi, math.pi)
        reach = Pose(0.0, 0.0, heading).to_map(outline)[:, 0].max()
        x = 20.0 - reach + rng.uniform(0.0, 0.02)
        motion = Motion(x, 10.0, heading, *rng.uniform(-6.0, 6.0, 3))
        after, touching = contact.slide(track, motion, motion, outline, friction, weight)
        assert energy(after) <= energy(motion) + 1e-9
        assert contact.depth(track, after, outline) < 0.001
        touched += touching
    assert touched > 250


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
        **dict.fromkeys(AUTONOMY),
        **dict.fromkeys(ASSISTS),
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


@pytest.mark.parametrize("source", AUTONOMY)
def test_an_algorithm_drives_until_a_person_does(source):
    wanted = DriveCommand(6.0, -0.4)
    assert command(**{source: wanted})[0] == wanted
    asked, by = command(**{source: wanted}, keyboard=ManualInput(1.0, 0.0, True))
    assert (asked.speed, by.source) == (3.0, "keyboard")
    assert command(**{source: wanted}, now=5.0, age=0.3) == command()
    asked, by = command(**{source: wanted}, hold=True)
    assert (asked, by.source) == (DriveCommand(0.0, 0.0), source)


def test_a_program_goes_before_a_driver():
    asked, by = command(program=DriveCommand(1.0, 0.0), driver=DriveCommand(2.0, 0.0))
    assert (asked.speed, by.source) == (1.0, "program")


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


def test_strength_is_how_far_the_command_moves_toward_the_advice():
    asked = DriveCommand(4.0, 0.2)
    wanted = {"acting": True, "speed": 2.0, "steering": -0.2}
    assert merge(asked, [Advice(strength=0.0, **wanted)]) == asked
    assert merge(asked, [Advice(strength=1.0, **wanted)]) == DriveCommand(2.0, -0.2)
    some = merge(asked, [Advice(strength=0.25, **wanted)])
    assert (some.speed, some.steering) == pytest.approx((3.5, 0.1))


def test_a_speed_limit_only_slows_down_and_only_its_own_direction():
    limit = Advice(True, fastest=1.0)
    assert merge(DriveCommand(4.0, 0.2), [limit]) == DriveCommand(1.0, 0.2)
    for speed in (0.5, -3.0):
        assert merge(DriveCommand(speed, 0.2), [limit]) == DriveCommand(speed, 0.2)
    assert merge(DriveCommand(-3.0, 0.0), [Advice(True, fastest_back=0.0)]).speed == 0.0


@pytest.mark.parametrize("first, second, speed", [(3, 7, 1.0), (7, 3, 2.0)])
def test_the_highest_priority_has_the_last_word(first, second, speed):
    limit = Advice(True, priority=second, fastest=1.0)
    faster = Advice(True, priority=first, speed=2.0)
    assert merge(DriveCommand(0.0, 0.0), [limit, faster]).speed == speed


def test_of_two_with_the_same_priority_the_later_one_in_the_list_wins():
    for order in (ASSISTS, ASSISTS[::-1]):
        given = {name: Advice(True, speed=float(ASSISTS.index(name))) for name in order}
        asked, by = command(driver=DriveCommand(9.0, 0.0), **given)
        assert (asked.speed, by.helping) == (len(ASSISTS) - 1.0, ASSISTS)


def test_an_assist_that_is_covered_completely_does_not_count_as_helping():
    low, top = Advice(True, steering=0.1, priority=3), {"speed": -1.0, "steering": 0.2}
    for strength, helping in ((1.0, ("recovery",)), (0.5, ("steer_assist", "recovery"))):
        over = Advice(True, priority=7, strength=strength, **top)
        by = command(driver=DriveCommand(1.0, 0.0), steer_assist=low, recovery=over)[1]
        assert by.helping == helping


def test_advice_counts_until_it_is_old_and_never_moves_a_held_car():
    driver, pushing = DriveCommand(2.0, 0.0), Advice(True, speed=5.0)
    asked, by = command(driver=driver, brake_assist=pushing)
    assert (asked.speed, by.helping) == (5.0, ("brake_assist",))
    asked, by = command(driver=driver, brake_assist=pushing, hold=True)
    assert (asked, by.helping) == (DriveCommand(0.0, 0.0), ())
    asked, by = command(driver=driver, brake_assist=pushing, age=0.3)
    assert (asked, by.helping) == (DriveCommand(0.0, 0.0), ())
    asked, by = command(driver=driver, brake_assist=Advice(True, strength=0.0, speed=5.0))
    assert (asked, by.helping, by.showing) == (driver, (), ("brake_assist",))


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


def test_a_program_drives_within_the_limits_of_the_car(sim):
    for _ in range(40):
        sim.command(DriveCommand(np.float64(4.0), 0.0))
        sim.runtime.advance(0.025)
    assert sim.state.speed == pytest.approx(4.0, abs=0.1)
    sim.command(DriveCommand(-100.0, 0.0))
    sim.runtime.advance(0.2)
    assert sim.state.speed > 4.0 - 0.2 * CAR.max_braking - 0.1
    sim.command(DriveCommand(0.0, 9.0))
    sim.runtime.advance(0.2)
    assert sim.state.steering == CAR.max_steering
    for wrong in (math.nan, math.inf):
        with pytest.raises(ValueError, match="cannot follow"):
            sim.command(DriveCommand(1.0, wrong))


@AT_WALLS
def test_a_wall_stops_the_car_and_it_can_reverse_away(sim, at_walls):
    sim.runtime.slots["physics"].tune(at_walls=at_walls)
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


def test_the_state_counts_laps_until_the_car_is_put_down_again(sim):
    sim.generate_map(TrackOptions(seed=5, length=20.0, bends=0.0))
    driver, physics = sim.runtime.slots["driver"], sim.runtime.slots["physics"]
    driver.tune(mode="on", speed=4.0)
    sim.runtime.advance(7.0)  # a lap takes about 5 s
    assert sim.state.laps == 1
    physics.switch(next(name for name in PHYSICS.names() if name != physics.entry))
    sim.runtime.advance(5.0)
    assert sim.state.laps == 2
    sim.reset()
    sim.runtime.advance(1.0)
    assert sim.state.laps == 0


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
