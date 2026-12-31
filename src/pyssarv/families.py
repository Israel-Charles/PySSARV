"""Every family of interchangeable modules."""

from pyssarv.assist.braking import BRAKING
from pyssarv.assist.recovery import RECOVERY
from pyssarv.assist.steering import STEERING
from pyssarv.demo.signals import SIGNALS
from pyssarv.driver import DRIVER
from pyssarv.odometry import ODOMETRY
from pyssarv.sim.physics import PHYSICS

FAMILIES = (PHYSICS, ODOMETRY, DRIVER, STEERING, BRAKING, RECOVERY, SIGNALS)
