"""A simulated car on a track, ready to drive, tune and take apart."""

from __future__ import annotations

import dataclasses
import math
import threading
from pathlib import Path
from typing import Any, ClassVar

import numpy as np

from pyssarv.assist.braking import BRAKING
from pyssarv.assist.recovery import RECOVERY
from pyssarv.assist.steering import STEERING
from pyssarv.car_specs import CarSpecs, CarSpecsModule
from pyssarv.control import PRIORITY, Control
from pyssarv.core import ConfigStore, Runtime
from pyssarv.driver import DRIVER
from pyssarv.maps import MapError, MapFolder, Track, TrackOptions, generate
from pyssarv.messages import CarState, DriveCommand, ManualInput, Pose
from pyssarv.record.info import BY_HAND
from pyssarv.record.recorder import Recorder
from pyssarv.sim.laps import room_beside
from pyssarv.sim.lidar import Lidar
from pyssarv.sim.physics import PHYSICS, fits

__all__ = ["PHYSICS", "Lidar", "Simulation"]


class Simulation:
    """The modules of a simulated car, and what a person can do to it.

    Everything here can be called from any thread, before or while `runtime` runs.
    """

    kind: ClassVar[str] = "simulator"
    real: ClassVar[frozenset[str]] = frozenset()  # its real parts: "wheels" or "LiDAR"
    deadman: ClassVar[bool] = False  # it only moves while a person holds a button

    def __init__(
        self,
        track: Track | None = None,
        store: ConfigStore | None = None,
        maps: str | Path | None = None,
        physics: str = "single_track",
        recordings: str | Path = "recordings",
    ) -> None:
        self.maps = MapFolder(maps) if maps is not None else None
        self.runtime = Runtime(store)
        self.runtime.add("car_specs", CarSpecsModule)
        self._add_control()
        self.runtime.add("driver", DRIVER, "follow_wall")
        self.runtime.add("steer_assist", STEERING, "walls")
        self.runtime.add("brake_assist", BRAKING, "path")
        self.runtime.add("recovery", RECOVERY, "back_out")
        self._add_car(physics)
        self._add_lidar()
        self.recorder = Recorder(self.runtime, self.about_run, recordings, store)
        self._lock = threading.RLock()
        self.use_track(track or generate())

    @property
    def track(self) -> Track:
        return self._track

    @property
    def car_specs(self) -> CarSpecs:
        return self.runtime.slots["car_specs"].params

    @property
    def state(self) -> CarState | None:
        """The car's true state, once it has moved for the first time."""
        latest = self.runtime.read("true_state")
        return latest.value if latest else None

    def use_track(self, track: Track) -> None:
        """Change the track. The car goes to its start."""
        # Slow the first time, so not left to a module.
        _ = track.distance, track.depths, track.start
        with self._lock:
            self._track = track
            self.runtime.publish("track", track)
            self._show()

    def load_map(self, name: str) -> Track:
        """Use a map from the map folder."""
        track = self._folder().load(name)
        self.use_track(track)
        return track

    def generate_map(self, options: TrackOptions, save_as: str | None = None) -> Track:
        """Use a generated track, and save it if it is given a name."""
        track = generate(options, save_as)
        if save_as:
            self._folder().save(track)
        self.use_track(track)
        return track

    def place(self, pose: Pose) -> None:
        """Put the car somewhere, standing still."""
        with self._lock:
            if not fits(self._track, self.car_specs, pose):
                raise MapError("the car does not fit there")
            self.runtime.publish("placement", pose)
            self._show()

    def reset(self) -> None:
        """Put the car back at the start."""
        with self._lock:
            # A new object each time, since the physics reacts to a placement it has not seen.
            self.runtime.publish("placement", Pose(*self._track.start))
            self._show()

    def start_here(self) -> None:
        """Make the car's place the start of this map, with a line from wall to wall."""
        with self._lock:
            if self.state is None:
                raise MapError("the car is not on the map yet")
            pose = self.state.pose
            left, right = room_beside(self._track, pose)
            ends = pose.to_map(np.array([[0.0, left], [0.0, -right]]))
            line = tuple(tuple(map(float, end)) for end in ends)
            if self.maps and self._track.name in self.maps.names():
                self.maps.save_start_line(self._track.name, line)
            self._track = dataclasses.replace(self._track, start_line=line)
            _ = self._track.distance, self._track.depths
            self.runtime.publish("track", self._track)
            self._show()

    def set_speed(self, speed: float) -> None:
        """Speed time up, slow it down, or freeze it with 0."""
        if self.real and speed != 1:
            raise ValueError(f"only real time works with real {' and '.join(sorted(self.real))}")
        self.runtime.set_speed(speed)

    def hold(self, held: bool = True) -> None:
        """Stop the car and keep it still, or let it go."""
        self.runtime.publish("hold", held)

    def drive(self, source: str, asked: ManualInput) -> None:
        """Pass on what a person asks for. Repeat it, since an old request stops the car."""
        if source not in PRIORITY:
            raise ValueError(f"'{source}' cannot drive (use {' or '.join(PRIORITY)})")
        self.runtime.publish(source, asked)

    def command(self, command: DriveCommand) -> None:
        """Drive from a program. It goes before a driver, and a person takes over from both.

        Repeat it, since an old command stops the car. The car's limits apply.
        """
        command = DriveCommand(float(command.speed), float(command.steering))
        if not (math.isfinite(command.speed) and math.isfinite(command.steering)):
            raise ValueError(f"the car cannot follow {command}")
        self.runtime.publish("program", command)

    def about_run(self) -> dict[str, Any]:
        """What a recording says about the car and how it is driven."""
        driver = self.runtime.slots["driver"]
        return {
            "kind": self.kind,
            "map": self.track.name,
            "driver": driver.entry if driver.params.mode == "on" else BY_HAND,
        }

    def left_alone(self) -> None:
        """Called when the last person who could stop the car from a page has gone."""

    def _add_control(self) -> None:
        self.runtime.add("control", Control)

    def _add_car(self, physics: str) -> None:
        """Add what follows the commands."""
        self.runtime.add("physics", PHYSICS, physics)

    def _add_lidar(self) -> None:
        self.runtime.add("lidar", Lidar)

    def _folder(self) -> MapFolder:
        if self.maps is None:
            raise MapError("there is no map folder")
        return self.maps

    def _show(self) -> None:
        """Let a change be seen while time is frozen."""
        if self.runtime.speed == 0.0:
            self.runtime.refresh("physics", "lidar")
