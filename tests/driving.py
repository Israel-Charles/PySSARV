"""Tracks and drivers for the tests of the assists."""

import math

import numpy as np

from pyssarv.car_specs import CarSpecs
from pyssarv.maps import Track
from pyssarv.messages import DriveCommand, Pose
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
