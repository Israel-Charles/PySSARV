import math

import numpy as np
import pytest

from driving import CAR, HALF, assisted, hall
from pyssarv.driver import DRIVER, View
from pyssarv.driver.follow_wall import FollowWall, _first_of_left_wall
from pyssarv.driver.follow_wall_pid import FollowWallPid
from pyssarv.maps import Track, TrackOptions, generate
from pyssarv.messages import DriveCommand, ManualInput, Odometry, Pose, Scan

SIDES = ["left", "right", "middle", "inside"]
METHODS = [("follow_wall", side) for side in SIDES]
METHODS += [("follow_wall_pid", side) for side in SIDES[:3]]


def driving(track, start=None, backward=False, **driver):
    """A car at the start of a track, with a driver switched on."""
    sim = assisted(track, driver=driver)
    pose = start or track.start
    if backward:
        pose = Pose(pose.x, pose.y, pose.heading + math.pi)
    sim.place(pose)
    sim.runtime.advance(0.02)
    return sim


def go(sim, seconds, skip=0.0):
    """Let the driver drive. Returns how far it goes, and its room to the left and the right.

    One row of room per 0.05 s, from the side of the car, without the first `skip` seconds.
    """
    far, rooms = 0.0, []
    for i in range(round(seconds / 0.05)):
        sim.runtime.advance(0.05)
        far += sim.state.speed * 0.05
        if i * 0.05 >= skip:
            rooms.append(room_beside(sim))
    return far, np.array(rooms)


def room_beside(sim):
    """The nearest wall on each side, without the noise of the LiDAR."""
    ways = []
    for side in (1, -1):
        angles = side * np.radians(np.arange(40, 141, 5))
        away = np.arange(0.0, 6.0, 0.02)
        rays = away[None, :, None] * np.stack([np.cos(angles), np.sin(angles)], axis=1)[:, None]
        rays[..., 0] += CAR.lidar_forward
        free = sim.track.is_free(sim.state.pose.to_map(rays.reshape(-1, 2))).reshape(rays.shape[:2])
        ways.append(away[np.where(free.all(axis=1), -1, free.argmin(axis=1))].min())
    return np.array(ways) - CAR.width / 2


def rounds(sim, seconds):
    """Let the driver drive in a `square`. Returns how often it goes around the block."""
    turned, last = 0.0, None
    for _ in range(round(seconds / 0.05)):
        sim.runtime.advance(0.05)
        angle = math.atan2(sim.state.pose.y, sim.state.pose.x)
        turned += math.remainder(angle - last, math.tau) if last is not None else 0.0
        last = angle
    return turned / math.tau


def square(width=2.0, side=12.0, blocks=()):
    """A hallway around a block, with four square corners. The middle of the block is at 0.

    More blocks go from one x to another and from one y to another.
    """
    wide, cells = round(width / 0.05), round(side / 0.05)
    free = np.zeros((cells + 2, cells + 2), dtype=bool)
    free[1:-1, 1:-1] = True
    free[1 + wide : -1 - wide, 1 + wide : -1 - wide] = False
    for x1, x2, y1, y2 in blocks:
        rows, columns = (((np.array(ends) + side / 2) / 0.05).round().astype(int) + 1
                         for ends in ((y1, y2), (x1, x2)))  # fmt: skip
        free[slice(*rows), slice(*columns)] = False
    return Track("square", free, 0.05, Pose(-side / 2 - 0.05, -side / 2 - 0.05, 0.0))


# In the hallway below the block, once around it takes 40 m.
BELOW = {way: Pose(0.0, -5.0, 0.0 if way > 0 else math.pi) for way in (1, -1)}


# Laps


@pytest.mark.parametrize("backward", [False, True])
@pytest.mark.parametrize("width", [1.2, 2.0])
@pytest.mark.parametrize("method, side", METHODS)
def test_it_drives_a_lap_without_touching_a_wall(method, side, width, backward):
    track = generate(TrackOptions(seed=3, length=30.0, width=width))
    sim = driving(track, backward=backward, method=method, side=side, speed=3.0)
    far, _ = go(sim, 12.0)
    assert sim.state.contacts == 0
    assert far > 28.0
    assert sim.runtime.read("control").value.source == "driver"


@pytest.mark.parametrize("way", BELOW)
@pytest.mark.parametrize("side", SIDES)
def test_it_takes_square_corners_to_both_sides(side, way):
    sim = driving(square(), BELOW[way], side=side)
    assert way * rounds(sim, 14.0) > 0.6
    assert sim.state.contacts == 0


@pytest.mark.parametrize("side", SIDES)
def test_it_drives_around_a_box(side):
    track = square(blocks=[(1.85, 2.15, -4.85, -4.55)])  # 0.55 m from the inner wall
    sim = driving(track, BELOW[1], side=side)
    assert rounds(sim, 6.0) > 0.2
    assert sim.state.contacts == 0


# The room it keeps


@pytest.mark.parametrize("method", DRIVER.names())
@pytest.mark.parametrize("distance", [0.3, 0.8])
@pytest.mark.parametrize("side", ["left", "right"])
def test_it_keeps_its_distance_to_the_wall_it_follows(method, distance, side):
    sim = driving(hall(30.0, 3.0), Pose(2.0, 0.0, 0.0), method=method, side=side, distance=distance)
    _, rooms = go(sim, 9.0, skip=5.0)
    room = rooms[:, SIDES.index(side)]
    assert np.abs(room - distance).max() < 0.06


@pytest.mark.parametrize("method, side", [m for m in METHODS if m[1] in ("middle", "inside")])
def test_the_middle_has_the_same_room_on_both_sides(method, side):
    sim = driving(hall(30.0, 3.0), Pose(2.0, 0.8, 0.2), method=method, side=side)
    _, rooms = go(sim, 9.0, skip=5.0)
    assert np.abs(rooms[:, 0] - rooms[:, 1]).max() < 0.1


@pytest.mark.parametrize("side", ["left", "right"])
def test_a_distance_that_does_not_fit_leads_to_the_middle(side):
    sim = driving(hall(30.0, 1.4), Pose(2.0, 0.0, 0.0), side=side, distance=2.0)
    _, rooms = go(sim, 6.0, skip=2.0)
    assert np.abs(rooms[:, 0] - rooms[:, 1]).max() < 0.1


@pytest.mark.parametrize("method", DRIVER.names())
@pytest.mark.parametrize("side", ["left", "right"])
def test_a_wall_far_away_is_reached_without_going_in_circles(method, side):
    way = 1 if side == "left" else -1
    sim = driving(hall(40.0, 9.0), Pose(10.0, -way * 2.5, 0.0), method=method, side=side)
    turned = []
    for _ in range(180):
        sim.runtime.advance(0.05)
        turned.append(way * sim.state.pose.heading)
    assert min(turned) > -0.5
    assert max(turned) < 1.0
    assert room_beside(sim)[SIDES.index(side)] == pytest.approx(0.5, abs=0.1)


def test_inside_is_closer_to_the_inner_wall_of_a_bend():
    track = generate(TrackOptions(seed=3, length=30.0, width=2.0))
    nearest = {}
    for side in ("middle", "inside"):
        _, rooms = go(driving(track, side=side, distance=0.3), 14.0, skip=2.0)
        nearest[side] = np.percentile(rooms.min(axis=1), 10)
    assert nearest["middle"] == pytest.approx(0.85, abs=0.06)
    assert nearest["inside"] == pytest.approx(0.3, abs=0.06)


# What it measures


def view(points=(), scan=None, speed=0.0):
    return View(scan, np.array(points, dtype=float), Odometry(speed, 0.0), CAR, 0.0)


def wall(first, last):
    """Hits every 10 cm between two points, seen from the LiDAR."""
    count = round(math.dist(first, last) / 0.1) + 1
    return np.linspace(first, last, count) + np.array([CAR.lidar_forward, 0.0])


@pytest.mark.parametrize("side", ["left", "right", "middle"])
def test_the_walls_are_told_apart_at_the_opening_and_not_at_the_farthest_hit(side):
    # The way goes on to the left. The farthest hit is in the corner ahead on the right.
    right = np.concatenate([wall((-1, -1), (6, -1)), wall((6, -1), (4, 2))])
    left = wall((2, 1), (-1, 1))
    points = np.concatenate([right, left]) - np.array([CAR.lidar_forward, 0.0])
    assert _first_of_left_wall(points, side) == len(right)
    mirrored = points[::-1] * (1, -1)
    other = {"left": "right", "right": "left"}.get(side, side)
    assert _first_of_left_wall(mirrored, other) == len(left)


@pytest.mark.parametrize("room, walls", [(0.5, "left"), (0.8, "right")])
def test_a_box_belongs_to_the_wall_it_is_too_close_to(room, walls):
    # The left wall ends after 5 m, and is seen on both sides of a box.
    side = 1.0 - room
    right = np.concatenate([wall((-1, -1), (8, -1)), wall((8, -1), (8, 0))])
    box, left = wall((2, side - 0.3), (2, side)), wall((5, 1), (-1, 1))
    points = np.concatenate([right, box, left]) - np.array([CAR.lidar_forward, 0.0])
    first = len(right) if walls == "left" else len(right) + len(box)
    assert _first_of_left_wall(points, "left") == first


def test_a_wall_that_comes_closer_on_the_way_counts():
    straight = [wall((-1, -1), (6, -1)), wall((4, 1), (-1, 1))]
    bulge = [straight[0], wall((4, 1), (1, 1)), wall((1, 0.6), (0.6, 0.6)), wall((0.6, 1), (-1, 1))]
    for walls, expected in ((straight, 1.0), (bulge, 0.6)):
        left, right, *_ = FollowWall().look(view(np.concatenate(walls)), 2.0)
        assert left.ahead == pytest.approx(expected - HALF, abs=0.01)
        assert right.ahead == pytest.approx(1.0 - HALF, abs=0.01)


@pytest.mark.parametrize("turned", [-0.3, 0.0, 0.3])
def test_two_beams_give_the_distance_and_the_angle(turned):
    # Two walls, 1 m to the left and 2 m to the right of a car that is turned to the left.
    angles = np.radians(np.linspace(-135, 135, 1081))
    toward = np.sin(angles + turned)
    ranges = np.where(toward > 0, 1.0, -2.0) / np.where(np.abs(toward) < 1e-3, 1e-3, toward)
    scan = Scan(ranges.clip(0, 30), angles[0], angles[1] - angles[0], 30.0)
    left, right, *_ = FollowWallPid().look(view(scan=scan), 0.5)
    assert (left.now + HALF, right.now + HALF) == pytest.approx((1.0, 2.0), abs=0.01)
    gone = 0.5 * math.sin(turned)
    assert left.ahead - left.now == pytest.approx(-gone, abs=0.01)
    assert right.ahead - right.now == pytest.approx(gone, abs=0.01)


def test_the_three_parts_of_pid():
    def steered(*offs, **gains):
        driver = FollowWallPid(FollowWallPid.Params(**({"kp": 0.0} | gains)))
        return [driver.steer(off, 0.1) for off in offs]

    assert steered(0.2, 0.1, kp=2.0) == pytest.approx([0.4, 0.2])
    assert steered(0.2, 0.2, -0.1, ki=1.0) == pytest.approx([0.02, 0.04, 0.03])
    assert steered(*[1.0] * 9, ki=1.0)[-1] == pytest.approx(0.3)  # no more than this
    assert steered(0.2, 0.3, 0.3, kd=0.5) == pytest.approx([0.0, 0.5, 0.0])


# Speed


def test_it_goes_slower_through_bends_when_it_may_corner_less():
    track = generate(TrackOptions(seed=3, length=30.0, width=2.0))
    far = [go(driving(track, speed=5.0, cornering=c), 6.0)[0] for c in (2.0, 6.0)]
    assert far[0] < 0.8 * far[1]


@pytest.mark.parametrize("method", DRIVER.names())
def test_it_slows_down_for_a_wall_ahead_until_it_creeps(method):
    sim = driving(hall(14.0, 1.2), Pose(1.0, 0.0, 0.0), method=method, speed=6.0)
    fastest = crash = 0.0
    while not sim.state.contacts and sim.runtime.now < 10.0:
        crash = sim.state.speed
        fastest = max(fastest, crash)
        sim.runtime.advance(0.02)
    assert fastest > 5.5
    assert crash < 0.5
    assert sim.runtime.read("asked").value.speed == pytest.approx(0.3)


# Who drives


def test_off_and_show_leave_the_car_alone():
    track = hall()
    for mode, drawn in (("off", False), ("show", True)):
        sim = driving(track, Pose(2.0, 0.0, 0.0), mode=mode)
        far, _ = go(sim, 1.0)
        assert far == 0.0
        assert sim.runtime.read("control").value.source == "none"
        assert bool(sim.runtime.read("draw_driver").value.shapes) == drawn


def test_a_person_and_a_program_take_over_and_give_back():
    sim = driving(hall(), Pose(2.0, 0.0, 0.0))
    go(sim, 1.0)
    for take, source in (
        (lambda: sim.command(DriveCommand(1.0, 0.0)), "program"),
        (lambda: sim.drive("keyboard", ManualInput(0.5, 0.0, True)), "keyboard"),
    ):
        take()
        sim.runtime.advance(0.05)
        assert sim.runtime.read("control").value.source == source
        sim.runtime.advance(0.4)
        assert sim.runtime.read("control").value.source == "driver"


def test_switched_off_or_held_the_car_stops():
    sim = driving(hall(), Pose(2.0, 0.0, 0.0))
    go(sim, 1.0)
    assert sim.state.speed > 1.5
    sim.hold(True)
    go(sim, 1.0)
    assert sim.state.speed == pytest.approx(0.0, abs=0.01)
    sim.hold(False)
    go(sim, 1.0)
    assert sim.state.speed > 1.5
    sim.runtime.slots["driver"].tune(mode="off")
    go(sim, 1.2)
    assert sim.state.speed == pytest.approx(0.0, abs=0.01)


def test_another_method_takes_over_with_the_same_settings():
    sim = driving(hall(), Pose(2.0, 0.0, 0.0), side="right", speed=1.5, distance=0.7)
    slot = sim.runtime.slots["driver"]
    slot.switch("follow_wall_pid")
    go(sim, 1.0)
    p = slot.params
    assert (slot.entry, p.mode, p.side, p.speed, p.distance) == (
        "follow_wall_pid", "on", "right", 1.5, 0.7
    )  # fmt: skip
    slot.switch("follow_wall")
    slot.tune(side="inside")
    slot.switch("follow_wall_pid")
    go(sim, 1.0)
    assert (slot.entry, slot.params.side, slot.params.speed) == ("follow_wall_pid", "right", 1.5)
    assert sim.state.speed == pytest.approx(1.5, abs=0.1)


# With the assists


def test_the_assists_get_it_around_a_corner_that_the_classic_way_does_not_see():
    # Two beams on the outer wall do not see that the way turns to the other side.
    alone = {"method": "follow_wall_pid", "side": "left"}
    sim = driving(square(), BELOW[-1], **alone)
    assert -rounds(sim, 12.0) < 0.2
    assert sim.state.contacts > 0
    sim = assisted(square(), driver=dict(alone), brake_assist={}, recovery={})
    sim.place(BELOW[-1])
    assert -rounds(sim, 24.0) > 0.6
    assert sim.state.contacts == 0
