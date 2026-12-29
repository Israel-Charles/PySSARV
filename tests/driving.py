"""Tracks, and ways to drive on them, for the tests of assists and drivers."""

import math

import numpy as np

from pyssarv.car_specs import CarSpecs
from pyssarv.driver import View
from pyssarv.maps import Track
from pyssarv.messages import DriveCommand, Odometry, Pose
from pyssarv.sim import Simulation

CAR = CarSpecs()
FRONT, REAR, HALF = CAR.corners()[0, 0], CAR.corners()[1, 0], CAR.width / 2


def hall(length=30.0, width=3.0, blocks=()):
    """A straight hall that ends at a wall, `length` meters from 0.

    A block is a solid rectangle from one x to another and from one y to another.
    """
    free = np.zeros((round(width / 0.05) + 2, round(length / 0.05) + 2), dtype=bool)
    free[1:-1, 1:-1] = True
    for x1, x2, y1, y2 in blocks:
        rows, columns = ((np.array(ends) / 0.05).round().astype(int) + 1
                         for ends in ((y1 + width / 2, y2 + width / 2), (x1, x2)))  # fmt: skip
        free[slice(*rows), slice(*columns)] = False
    return Track("hall", free, 0.05, Pose(-0.05, -width / 2 - 0.05, 0.0))


def assisted(track, physics="single_track", x=2.0, y=0.0, **assists):
    """A simulation with some assists switched on, given by slot with their settings.

    In a hall, the car starts at x and y.
    """
    sim = Simulation(track, physics=physics)
    for slot, values in assists.items():
        method = values.pop("method", None)
        if method:
            sim.runtime.slots[slot].switch(method)
        sim.runtime.slots[slot].tune(**({"mode": "on"} | values))
    sim.runtime.advance(0.02)
    if track.name == "hall":
        sim.place(Pose(x, y, 0.0))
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


def follow_the_middle(sim, speed, seconds, assist, wobble=0.0):
    """Drive along the middle of a generated track. Returns the share of time an assist acts.

    `wobble` is how far the driver swings the wheels from side to side.
    """
    line, acting, steps = sim.track.centerline[:, :2], 0, round(seconds / 0.02)
    for step in range(steps):
        pose = sim.state.pose
        nearest = int(np.hypot(*(line - pose[:2]).T).argmin())
        spacing = np.hypot(*(line[nearest] - line[nearest - 1]))
        target = line[(nearest + round(0.9 / spacing)) % len(line)] - pose[:2]
        toward = math.atan2(target[1], target[0]) - pose.heading
        bend = 2 * math.sin(toward) / np.hypot(*target)
        steering = math.atan(CAR.wheelbase * bend) + wobble * math.sin(step * 0.02 * 4)
        sim.command(DriveCommand(speed, steering))
        sim.runtime.advance(0.02)
        acting += sim.runtime.read(assist).value.acting
    return acting / steps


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


def view(points=(), scan=None, speed=0.0):
    """What a driver knows. The points are seen from the rear axle."""
    return View(scan, np.array(points, dtype=float).reshape(-1, 2), Odometry(speed, 0.0), CAR, 0.0)
