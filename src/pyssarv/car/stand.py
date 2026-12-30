"""The real car with its wheels off the ground, driving on a simulated track.

The motor and the steering are real. The map, the walls and the LiDAR are simulated, and the car
moves through them as its wheels turn.
"""

from __future__ import annotations

from typing import ClassVar

from pyssarv.car.vesc import Vesc
from pyssarv.car_specs import CarSpecs
from pyssarv.core import Inputs
from pyssarv.messages import STALE_S, DriveCommand, Telemetry
from pyssarv.sim import Simulation
from pyssarv.sim.physics import Motion, Physics, WallParams
from pyssarv.sim.physics.kinematic import Kinematic


class Measured(Kinematic):
    """The car moves as fast as its real wheels turn, and turns as they are steered.

    Wheels in the air never slide, and speed up faster than on the ground.
    """

    inputs: ClassVar = {**Physics.inputs, "telemetry": Telemetry}
    Params = WallParams

    def wanted(self, inputs: Inputs) -> DriveCommand:
        telemetry = inputs["telemetry"]
        if telemetry is None or inputs.age("telemetry") > STALE_S:
            return DriveCommand(0.0, self._steering)
        return DriveCommand(telemetry.speed, telemetry.steering)

    def accelerate(self, speed: float, motion: Motion, car: CarSpecs, dt: float) -> float:
        return (speed - motion.forward) / dt


class Stand(Simulation):
    """A simulation with real wheels. They stand still until `hold(False)`."""

    real = True

    def __init__(self, *args, **options) -> None:
        super().__init__(*args, **options)
        self.hold()

    def set_speed(self, speed: float) -> None:
        if speed != 1:
            raise ValueError("real wheels only turn in real time")

    def _add_car(self, physics: str) -> None:
        self.runtime.add("vesc", Vesc)
        self.runtime.add("physics", Measured)
