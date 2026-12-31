# Core runtime

How modules are written, connected, tuned and swapped. The examples run in order, as one script.

**Contents:** [Overview](#overview) · [Write a module](#write-a-module) · [Run it](#run-it) · [Tune it live](#tune-it-live) · [Swap it live](#swap-it-live) · [Control time](#control-time) · [Watch every step](#watch-every-step) · [Save settings](#save-settings) · [Add an entry from a file](#add-an-entry-from-a-file) · [Speed up a calculation](#speed-up-a-calculation) · [When something goes wrong](#when-something-goes-wrong)

---

## Overview

```mermaid
flowchart LR
    subgraph R["Runtime"]
        subgraph S1["Slot: controller"]
            M1["Module"]
        end
        subgraph S2["Slot: car"]
            M2["Module"]
        end
        T1(["throttle"])
        T2(["speed"])
        M1 --> T1 --> M2
        M2 --> T2 --> M1
    end
    F["Family"] -- "switch" --> S1
    C["Config folder"] <-- "save, load" --> S1
```

| Term | Meaning |
|---|---|
| Module | Code that runs at a set rate. It reads some topics and writes others |
| Topic | A named value. One module writes it, any number read the latest value |
| Parameters | A module's settings, with limits and descriptions |
| Family | Modules that can replace each other, picked by name |
| Slot | The place in the runtime where one module of a family runs |
| Runtime | Holds the slots and topics, and decides when each module steps |

## Write a module

A module declares its topics and parameters, and does its work in `step`. This one is a toy car that speeds up with throttle and slows down with drag.

```python
from pyssarv.core import Family, Module, ModuleParams, Runtime, param


class Car(Module):
    """A car that only moves forward."""

    inputs = {"throttle": float}
    outputs = {"speed": float}

    class Params(ModuleParams):
        power: float = param(5.0, min=0.0, max=20.0, unit="m/s^2", help="Push at full throttle.")
        drag: float = param(0.5, min=0.0, max=5.0, unit="1/s", help="Slows the car down.")

    def __init__(self, params=None):
        super().__init__(params)
        self.speed = 0.0

    def step(self, inputs, now):
        push = self.params.power * (inputs["throttle"] or 0.0)
        self.speed += (push - self.params.drag * self.speed) / self.params.rate_hz
        return {"speed": self.speed}
```

- `inputs["throttle"]` is `None` until something writes it. `inputs.age(...)` and `inputs.is_new(...)` tell how old it is and whether it changed since the last step.
- `now` is the time in seconds. Use it instead of the system clock, so the module also works faster than real time.
- `rate_hz` comes with `ModuleParams`. Use `rate_hz: float = rate(100.0)` for another default.
- Do slow work, such as loading a file, in `__init__`. It runs outside the loop, even when swapping.
- Open a port or connection in `step`, and let go of it in `close`. That is called when another module takes over, after an error, and when the runtime stops.
- Do not change a value after returning it, since readers share the same object.

A family groups modules that do the same job. Here are two ways to hold a speed:

```python
class Controller(Module):
    """Drives the throttle to hold a speed."""

    inputs = {"speed": float}
    outputs = {"throttle": float}

    class Params(ModuleParams):
        target: float = param(3.0, min=0.0, max=8.0, unit="m/s", help="Speed to hold.")


CONTROLLERS = Family("controller", Controller)


@CONTROLLERS.register("on_off")
class OnOff(Controller):
    """Full throttle below the target, none above."""

    def step(self, inputs, now):
        return {"throttle": 1.0 if (inputs["speed"] or 0.0) < self.params.target else 0.0}


@CONTROLLERS.register("proportional")
class Proportional(Controller):
    """Throttle in proportion to the speed missing."""

    class Params(Controller.Params):
        gain: float = param(0.5, min=0.0, max=5.0, help="Throttle per m/s missing.")

    def step(self, inputs, now):
        missing = self.params.target - (inputs["speed"] or 0.0)
        return {"throttle": min(1.0, max(0.0, self.params.gain * missing))}
```

## Run it

```python
runtime = Runtime()
runtime.add("car", Car)
runtime.add("controller", CONTROLLERS, "on_off")
```

There are two ways to run the same modules:

| | `advance(seconds)` | `start()` and `stop()`, or `with runtime:` |
|---|---|---|
| Speed | As fast as possible | Real time |
| Threads | None | One per module |
| Repeatable | Yes, exactly | No |
| Use for | Tests, benchmarks | Driving. A [recording](recording.md) of it can be repeated exactly |

```python
runtime.advance(5.0)
print(runtime.read("speed").value)  # about 3 m/s
```

A module can also be stepped alone, without a runtime:

```python
from pyssarv.core import Inputs

print(OnOff().step(Inputs.of(speed=1.0), now=0.0))  # {'throttle': 1.0}
```

## Tune it live

```python
controller = runtime.slots["controller"]
controller.tune(target=5.0)
runtime.advance(5.0)
print(runtime.read("speed").value)  # about 5 m/s
```

`tune` checks the values at once, and refuses any that are out of range or unknown. The change applies before the module's next step. `controller.params` always gives the values in use.

If a module computes something from its parameters, override `params_changed(self, old)` to compute it again.

`describe(controller.params)` lists each parameter with its type, value, default, limits, unit and description.

## Swap it live

```python
controller.switch("proportional")
controller.tune(target=2.0)
runtime.advance(5.0)
print(controller.entry, runtime.read("speed").value)  # below 2 m/s, since drag needs some throttle
```

- The new module is built first, then replaces the old one between two steps. The other modules keep running.
- Each entry remembers its values, so swapping back and forth keeps your tuning.
- To pass on state, such as a pose, return it from `hand_over` and read it in `take_over`.
- `runtime.pause("controller")` stops a module from stepping. It can still be tuned and swapped before `runtime.resume("controller")`.

## Control time

While running live, time can pass faster or slower, or stand still. Rates count in this time, so a 50 Hz module steps 100 times per real second at double speed.

```python
with runtime:
    runtime.set_speed(2.0)  # twice as fast
    runtime.set_speed(0.0)  # frozen: changes still apply, but no module steps
    runtime.refresh("car")  # step one module, without letting time pass
```

`runtime.publish("throttle", 1.0)` writes a topic from outside the modules, if no module writes it. Key presses reach the simulator this way.

## Watch every step

A watcher is told what each module reads and writes, how long that took, and when something is tuned or fails. The [recorder](recording.md) is one.

```python
from pyssarv.core import Watcher


class Slowest(Watcher):
    """Remembers the longest step of all."""

    slot, took = "", 0.0

    def stepped(self, step):
        if step.took > self.took:
            self.slot, self.took = step.slot, step.took


slowest = Slowest()
runtime.watch(slowest)
runtime.advance(1.0)
runtime.unwatch(slowest)
```

It is called in the thread of the module, between two steps, so it has to be quick. One that raises an error is not called again.

A run can be repeated from a recording if each module keeps to this:

- **It depends on nothing but** its inputs, `now`, its parameters and what it remembers. For chance, it keeps a NumPy generator in `self`.
- **What it remembers can be stored:** numbers, text, lists, dicts, sets, NumPy arrays and generators, and objects of its own package. Anything else, such as a thread or a file, begins fresh.
- **If it reads or moves something real,** it sets `outside = True`. A repeat then leaves it out, and plays back what it wrote.

## Save settings

Give the runtime a config folder to save and load parameters.

```python
from pyssarv.core import ConfigStore

runtime = Runtime(ConfigStore("config"))
controller = runtime.add("controller", CONTROLLERS, "proportional")

controller.tune(gain=0.8)
controller.save()  # config/controller/proportional.toml
controller.tune(gain=2.0)
controller.save(preset="wet")
controller.load()  # back to 0.8
controller.load("wet")  # 2.0
```

The file is plain TOML. Your comments are kept when it is saved again.

```toml
# Steps per second. (Hz, 0.1 to 1000)
rate_hz = 50.0
# Speed to hold. (m/s, 0 to 8)
target = 3.0
# Throttle per m/s missing. (0 to 5)
gain = 0.8

[presets.wet]
rate_hz = 50.0
target = 3.0
gain = 2.0
```

## Add an entry from a file

A family can load every file in its folder. [demo/signals](../src/pyssarv/demo/signals/__init__.py) does this with `Family("signal", Signal, package=__name__)`, and [square.py](../src/pyssarv/demo/signals/square.py) shows a complete entry. To add one, put a file next to it. `pyssarv list` shows the result.

Another installed package can add entries too, without changing PySSARV:

```toml
[project.entry-points."pyssarv.signal"]
triangle = "my_package.triangle"
```

## Speed up a calculation

A kernel is a slow calculation written twice: with NumPy, and as a loop for numba to compile. Callers do not need to know which one runs.

```python
import numpy as np

from pyssarv.compute import kernel


@kernel
def closest(ranges):
    return float(np.min(ranges))


@closest.loop
def _closest_loop(ranges):
    best = np.inf
    for value in ranges:
        if value < best:
            best = value
    return best


print(closest(np.array([3.0, 1.0, 2.0])))  # 1.0
```

- Choose the backend with `--backend auto`, `numpy` or `numba`, or with `backend = "numpy"` in `config/pyssarv.toml`.
- numba compiles on the first call, which can take a second. Call the kernel once in `__init__`.
- Test both versions with the `backend` fixture in [conftest.py](../tests/conftest.py).

## When something goes wrong

| Problem | What happens |
|---|---|
| A module raises an error | It stops and `runtime.status()` shows why. The others keep running. Switching starts it again, without the old state |
| A value is refused | `tune` raises `ParamError`, and nothing changes |
| A file in a family is broken | That entry is listed as failed, and the others still load |
| Two modules write one topic | `add` or `switch` raises `WiringError` |
| Nothing writes an input | It reads as `None`, and `runtime.unwritten()` lists it |
| A step runs late | Later steps keep to the original times. Steps missed completely are skipped and counted |

`runtime.status()` also gives each module's measured rate, how late its steps start, how long they take, and its load. The [simulator page](simulator.md#timing) shows the same numbers live.
