# Simulator

A simulated car with a LiDAR, driven and tuned from the browser. The Python examples run in order, as one script.

**Contents:** [Start](#start) · [The page](#the-page) · [Drivers](#drivers) · [Assists](#assists) · [Views](#views) · [Timing](#timing) · [Gamepads](#gamepads) · [Other devices](#other-devices) · [Maps](#maps) · [Physics models](#physics-models) · [Use it from Python](#use-it-from-python) · [Draw on the map](#draw-on-the-map)

---

## Start

```sh
pyssarv sim                                  # the first map in maps/, or a generated track
pyssarv sim --map ICRA_2025 --physics kinematic
pyssarv sim --share                          # let other devices open the page
```

```mermaid
flowchart LR
    P["Page"] -- "keyboard, gamepad, hold" --> C["control, 100 Hz"]
    A["Your program"] -- program --> C
    D["driver, 40 Hz"] -- driver --> C
    C -- command --> V["physics, 100 Hz"]
    C -- asked --> B["steer_assist, brake_assist, recovery, 100 Hz"]
    B -- advice --> C
    V -- odometry --> D
    V -- odometry --> B
    V -- true_state --> L["lidar, 40 Hz"]
    L -- scan --> D
    L -- scan --> B
    M["Map"] -- track --> V
    M -- track --> L
    K["car_specs, 10 Hz"] -- "size and limits" --> C
    K --> V
    K --> L
    K --> D
    K --> B
```

Each box is a [module](core.md), and each arrow is a topic.

## The page

| Part | What it does |
|---|---|
| Top bar | Freeze time or change its speed, [record](recording.md), see who is in control, stop the car, and choose [what to show](#views) |
| Map | Drag to move, scroll or pinch to zoom, twist or drag with Shift to turn. **Place car** puts the car where you press, facing where you drag |
| Timing | How often each module runs, and how well it keeps up |
| Drive | [The driver](#drivers), [assists](#assists), keys, gamepad, and the pages that are open |
| Map tab | Load or generate a track, go back to the start or move it, show or hide layers |
| Tune | Every parameter of every module, the physics model, and the method of the driver and the assists. Changes apply at once |
| Record | Name, note and options of a [recording](recording.md), and what to leave out |
| Topics | What the modules send each other, and how often |

- Point at a column heading, a parameter name or a button to see what it means.
- **Laps** counts full laps, from the start line back to it, in either direction. Going back and forth over the line counts nothing, and a car placed elsewhere starts its first lap at the line. Placing the car or going back to the start sets it to 0, as it does with the wall contacts.
- **− and +** beside a number take it from its lowest to its highest value in about 20 steps, or more if that makes them round. Hold one to go on. The arrow keys do the same in the field, the slider goes in finer steps, and any value in between can be typed. Rates and seeds change by 1.
- **Stop** brakes the car and holds it until you press Release. Holding it still is a good time to change settings.
- **Pause** freezes time. The car keeps its speed for when time resumes.
- **Record** keeps the run in a file, and **Save last 2 min** what just happened. **Runs** opens the page to [watch and repeat](recording.md#the-runs-page) them, and to [try a moment again](recording.md#try-again-from-here) with other settings.
- **Save** writes a module's values to `config/`, where the next start finds them. Presets are named sets in the same file.
- The car stops when it hears nothing for 0.25 s, such as when the page closes or loses its connection.

## Drivers

A driver drives by itself. It is off at first. <kbd>G</kbd> switches it off and on, and the Drive tab has its method and main settings.

| Method | What it does | Guide |
|---|---|---|
| `follow_wall` | Keeps its distance to a wall, using the whole scan: `left`, `right`, `middle`, or `inside` of each bend | [Following a wall](../guides/reactive/wall_following.md) |
| `follow_wall_pid` | The same with two beams and a PID controller, the classic way: `left`, `right` or `middle` | |
| `follow_gap` | Steers into the middle of the widest gap | [Following gaps](../guides/reactive/following_gaps.md) |
| `disparity_extender` | Leaves room for the car beside every edge, and goes where it can then get farthest | |
| `follow_gap_blaze` | The gap follower of [blaze_racer](https://github.com/airacer-ucf/blaze_racer), with the same settings | |
| `potential_field` | Everything near pushes the car away, and the way ahead pulls it on | [Potential field](../guides/reactive/potential_field.md) |

The guides explain every setting, and compare the methods.

- **`mode`** is `off`, `show` or `on`. `show` draws what the driver sees, and leaves the car alone.
- **Who drives:** the gamepad goes first, then the keyboard, then [your own program](#drive-with-your-own-algorithm), then the driver. Any key or stick that moves the car takes over, and the driver goes on when you let go. The readings show who it is.
- **Its limits have switches:** `slow_in_bends`, `slow_at_walls`, and for wall followers `never_past_middle`. All are on at first. `follow_gap_blaze` has three fixed speeds instead.
- **Changing the method** while driving keeps the settings that both have.
- **The assists** help a driver as they help you. With recovery and braking on, `follow_wall` also gets around ICRA 2025, and so does `disparity_extender` with a `view` of 90.
- **If a driver fails,** the car stops. The error and a Restart button are under Tune.
- **On the map,** each one draws what it goes by. A ring marks its aim.

  | Method | Drawing |
  |---|---|
  | `follow_wall` | A blue edge on the wall it follows, and lines from the place ahead to the walls |
  | `follow_wall_pid` | Its two beams |
  | `follow_gap`, `follow_gap_blaze` | The gap in blue, and the bubble around the nearest hit in red |
  | `disparity_extender` | The ground that the car can reach in blue, and the edges as red dots |
  | `potential_field` | Dots at the hits that push. Lines for the pull, the push in red, and both together |

## Assists

An assist helps whoever drives, a person or an algorithm. [Guides](../guides/README.md) explain how they work. All are off at first.

| Assist | Key | What it does | Methods |
|---|---|---|---|
| Steering | <kbd>L</kbd> | Turns the wheels when the driver's steering leads to where there is no way out. [Guide](../guides/safety/steering_assist.md) | `walls` keeps off everything the LiDAR sees, `line` stays near the line of a map |
| Braking | <kbd>B</kbd> | Slows the car so that it stops before a wall, and holds it there while the throttle is held. [Guide](../guides/safety/emergency_braking.md) | `path` looks along the car's curve, `ittc` straight ahead |
| Recovery | <kbd>X</kbd> | Backs up a little and turns when the car is stuck at a wall, then gives the car back. [Guide](../guides/safety/recovery.md) | `back_out`, with four ways to steer |

They work [well together](../guides/safety/all_together.md). Each one has the same three settings. Mode and strength are on the Drive tab, and all three under Tune:

| Setting | Values | Meaning |
|---|---|---|
| `mode` | `off`, `show`, `on` | `show` draws what it would do, and leaves the car alone |
| `strength` | 0 to 100% | How far it moves the command toward what it wants. At 100% it takes over. Below that, braking softens a crash but may not prevent it |
| `priority` | 1 to 9 | The assist with the highest has the last word. The arrows on the Drive tab change it too: the one at the top has the last word |

- **In the readings:** *Assists* says what they do, or would do. *Limiting speed* means that the car gets less throttle than asked for, and *braking* that it slows down.
- **When one cannot help,** the Drive tab says why, such as `line` on a map without a line. Generated tracks have one, and so do F1TENTH maps with a [centerline file](#maps).
- **Fine-tuning:** the guides explain every setting, and which one to change: [braking](../guides/safety/emergency_braking.md#fine-tuning), [steering](../guides/safety/steering_assist.md#fine-tuning), [recovery](../guides/safety/recovery.md#fine-tuning).
- **Always possible:** Stop wins over every assist, and reversing is never limited. Letting go of the throttle or reversing ends a recovery.
- **If an assist fails,** the car drives on without it, and the readings say so. The error and a Restart button are under Tune.
- **Changing the method** keeps mode, strength and priority. Everything else belongs to the method.

On the map, each one draws what it sees. Blue is a free way, and red is what it reacts to:

| Assist | Blue | Red |
|---|---|---|
| Steering, `walls` | The way out | The driver's way, with a ring where it touches a wall |
| Steering, `line` | The line ahead | The point it steers to |
| Braking | The distance needed to stop | The same while braking, with a ring at the point it brakes for |
| Recovery | The way back, and a line to where the car will face | |

## Views

| View | Key | Shows |
|---|---|---|
| Follow | <kbd>F</kbd> | The map around the car |
| Car up | <kbd>T</kbd> | The same, turned so that the car always faces up |
| First person | <kbd>V</kbd> | What the car sees: the walls and LiDAR hits |
| Hood | <kbd>V</kbd> again | The same, over the front half of the car |
| Chase | <kbd>V</kbd> again | The whole car from behind. Drag to look around it |
| Whole map | | The whole track, also after the window changes size |

- <kbd>Q</kbd> and <kbd>E</kbd> turn the map. The arrow between their buttons turns it upright again.
- First person, Hood and Chase are cameras on the car, with a small map of the whole track in the corner. + and − change how wide they see.
- **LiDAR hits** have the color of their distance: red is near, violet is far. The key is below the car's readings. Each doubling of the distance changes the color by the same amount, since most walls are within 2 m. `color_far` under Tune, lidar sets where the colors end.
- **Touching a wall:** the cameras show the part of the wall and the edge of the car in red when they are less than 2.5 cm apart. In Chase, a car behind a wall shows through it.
- Walls are drawn 40 cm high, since maps do not hold heights, and their lines may be up to 3 cm off the map's pixels. The red parts are exact. Switch off the Walls layer to see only what the LiDAR sees.
- **Clean view** (<kbd>C</kbd>) hides all panels except the car's readings, which move below the map so that they cover nothing. Stop stays within reach.
- The top bar also has buttons for dark or light, the timing panel, the side panel, and full screen. The browser remembers these choices, except for full screen. iPhones may not offer full screen.

## Timing

A car is only as quick as its loops. A command that comes 20 ms late at 8 m/s comes 16 cm too late.

| Column | Meaning | Look closer when |
|---|---|---|
| Rate | Steps per second: measured, of the number asked for | It is below what was asked |
| Late 99% | How long after its due time a step starts. 99 of 100 start within this | Above 5 ms |
| Step typical | How long one step usually takes to compute: half take less, half take more | It rises after a change |
| Step 99% | How long the slow steps take: 99 of 100 finish within this | It nears the time between steps, 10 ms at 100 Hz |
| Load | Share of the time spent working | The loads add up to more than about 70% |
| Skipped | Steps missed, because the module fell a whole period behind | It keeps growing |

Late and Step cover the last 5 seconds, Rate and Load the last 2. The strip on the right draws each step of the last 300 ms, and its width is how long the step took. Even gaps mean a steady loop.

- Rates count in simulated time. At 5x speed, everything steps five times as often in real time, and the load grows with it.
- If a module cannot keep up, install the `fast` extra, lower its rate, or slow time down.

## Gamepads

| Control | Does |
|---|---|
| Right and left trigger | Forward and reverse |
| Left stick | Steer |
| B or Circle | Stop and hold |
| Y or Triangle | [Record](recording.md), and end it |
| X or Square | Mark this moment in the recording |

Press any button to wake the gamepad, since browsers hide it until then. The Drive tab shows its name when it is ready.

- PlayStation and Xbox controllers use the layout browsers call standard, and so do others that present themselves as one.
- The Logitech F710 has an X/D switch on its back. Use X on Windows and Linux, and D on a Mac.
- The 8BitDo Ultimate 2C Wireless works on a Mac over Bluetooth. Its USB-C dongle [does not yet](plan.md#known-issues).
- If a gamepad is found but not usable, the Drive tab says so. Chrome knows the most layouts.
- Firefox, and possibly others, only allow gamepads on this computer or over a secure connection. The SSH tunnel [below](#other-devices) counts as this computer.

## Other devices

`pyssarv sim --share` prints two links, one to control the car and one to only watch. Each contains a key.

| | Control key | Watch key |
|---|---|---|
| See everything | Yes | Yes |
| Watch [recorded runs](recording.md#the-runs-page) | Yes | Yes |
| Stop the car | Yes | No |
| Take control, drive, tune, change maps | Yes | No |

- **One page is in control at a time.** The others watch. Anyone with the control key can take over, and the driver sees that it happened.
- **Each car has its own keys**, kept in `config/keys.toml`. A key for one car does not open another. Delete the file to get new ones, or write your own with 4 characters or more. Never commit it.
- **Short keys are easier to guess.** After a wrong key, a device waits a second before its next one counts, so trying all 4-digit keys takes hours rather than seconds. Use longer keys at a race.
- **A browser keeps its key.** To use another one, press **Key** at the top, or open the new link in the same tab.
- **Each car has a name**, shown in the page and its tab. Set `name` in `config/pyssarv.toml`.
- **Traffic is not encrypted**, so someone who can listen on the network could read a key. Where that matters, do not use `--share`. Start `pyssarv sim --no-browser` on the car, and open a tunnel from your computer:

  ```sh
  ssh -L 8000:localhost:8000 user@car
  ```

  Then open <http://localhost:8000>. This is encrypted, and only people with an account on the car can connect.

## Maps

One folder per map, in the format shared by ROS and the F1TENTH tools:

| File | Contents |
|---|---|
| `<name>/<name>.yaml` | Resolution, origin, and the image's name |
| `<name>/<name>.png` | White is free, black is not |
| `<name>/<name>.toml` | The start line. Other tools ignore it |
| `<name>/<name>_centerline.csv` | Optional: the middle of the track and its width |

Copy an F1TENTH map into `maps/` and it appears on the page, also when its files are named `<name>_map.yaml` or lie side by side.

```sh
pyssarv import-map track.yaml                         # also cleans up the image
pyssarv import-map track.tiff --resolution 0.05       # PNG, PGM, TIFF, BMP or JPEG
pyssarv generate-map --seed 7 --length 80 --bends 0.9
```

- Without a start line, the car starts in the widest place. To set one, put the car there and press **Start here**.
- The same seed and options always give the same track.

## Physics models

| Model | Behavior | Use it for |
|---|---|---|
| `kinematic` | The wheels never slip | First tests, low speed |
| `single_track` | Tires slip, and lose grip when pushed too hard | Racing |

To feel the difference, take a corner fast with each, or lower `grip` while driving. The side slip readout shows the slide.

### Hitting a wall

Two settings under Tune, physics decide what a wall does to the car. Each model keeps its own values.

| Setting | Value | Behavior |
|---|---|---|
| `at_walls` | `slide` (default) | The wall pushes the car back and turns it along the wall. A glancing hit costs some speed, a square one stops the car |
| | `stop` | The car stops dead at the first touch, at any angle. It can drive away, but not along the wall |
| `wall_friction` | 0 to 2, default 0.3 | How much speed is lost while sliding. At 0 the wall is like ice, at 2 a car that leans on it hardly moves |

- **For a driver that learns,** `stop` is the safer choice: with `slide`, leaning on a wall can be a fast way around a corner.
- The car's state has `touching`, true during contact, and `contacts`, the number of hits. Sliding along a wall for a long time is one contact, so use `touching` to count the time spent at walls.
- With `stop`, a car that keeps pressing against a rough wall can wedge itself, in about 1 of 500 crashes. Go back to the start with <kbd>R</kbd>, or choose `slide` until it is free.
- With `kinematic`, a glancing hit costs more speed, since its wheels cannot slip sideways.

### Add a model

Put a file in `src/pyssarv/sim/physics/` with a class that has a `move` method. The base class takes care of steering, motor limits and walls. Add `weight` if the model knows where the car's mass is, since that decides how a hit turns it. [kinematic.py](../src/pyssarv/sim/physics/kinematic.py) is a short one to start from.

## Use it from Python

No page is needed, and time passes as fast as the computer allows.

```python
from pyssarv.maps import TrackOptions, generate
from pyssarv.messages import ManualInput
from pyssarv.sim import Simulation

sim = Simulation(generate(TrackOptions(seed=7)), physics="kinematic")
for _ in range(20):
    sim.drive("keyboard", ManualInput(throttle=0.5, steering=0.0, active=True))
    sim.runtime.advance(0.05)

print(sim.state.speed)  # 1.5 m/s, half of the full speed by hand
scan = sim.runtime.read("scan").value
print(scan.ranges.size)  # 1081
```

The same steps with the same seeds give exactly the same result. To keep a run and look at it later, [record it](recording.md#use-it-from-python).

### Drive with your own algorithm

`sim.command` takes a speed in m/s and a front wheel angle in radians, positive to the left. This loop steers toward the side with more room:

```python
import numpy as np

from pyssarv.messages import DriveCommand

for _ in range(800):  # 20 seconds
    ranges = sim.runtime.read("scan").value.ranges
    front = ranges[180:-180].clip(max=5.0)  # from 90° right to 90° left
    right, ahead, left = (part.mean() for part in np.split(front, [240, 481]))
    sim.command(DriveCommand(speed=ahead, steering=0.5 * (left - right)))
    sim.runtime.advance(0.025)  # one turn of the LiDAR

print(sim.state.contacts)  # 0, it touched no wall
```

- It gets around generated tracks. Tighter ones, such as ICRA 2025, need a better algorithm.
- `sim.state` holds the true pose, speed, wall contacts and `laps`, for a reward or a score. [Hitting a wall](#hitting-a-wall) helps to choose what a crash does.
- `sim.reset()` puts the car back at the start, and `sim.place(Pose(x, y, heading))` anywhere it fits.
- A command counts for 0.25 s, then the car stops, or the [driver](#drivers) takes over if one is on. The gamepad and the keyboard go first, and `sim.hold()` stops the car whoever drives.

### Let an assist help

An [assist](#assists) helps an algorithm as it helps a person:

```python
brakes = sim.runtime.slots["brake_assist"]
brakes.tune(mode="on", strength=100)

sim.reset()
for _ in range(200):  # 5 seconds, straight at a wall
    sim.command(DriveCommand(speed=3.0, steering=0.0))
    sim.runtime.advance(0.025)

print(sim.state.contacts)  # 0, it stopped before the wall
print(sim.runtime.read("control").value.helping)  # ('brake_assist',)
brakes.switch("ittc")  # the other method, with the same mode and strength
```

- `helping` names the assists that are changing the command right now. An algorithm that is scored should not get credit for what they saved.
- `asked` is the topic with the command before the assists, and `command` the one after.

### Add a driver

A driver of your own can be tuned and switched like the built-in ones. This is the loop from above as one:

```python
from pyssarv.driver import DRIVER, Driver
from pyssarv.messages import Drawing


@DRIVER.register("more_room")
class MoreRoom(Driver):
    """Steers toward the side with more room."""

    def drive(self, now):
        front = now.scan.ranges[180:-180].clip(max=5.0)
        right, ahead, left = (part.mean() for part in np.split(front, [240, 481]))
        speed = min(self.params.speed, ahead)
        return DriveCommand(speed, steering=0.5 * (left - right)), Drawing()


driver = sim.runtime.slots["driver"]
driver.switch("more_room")
driver.tune(mode="on", speed=2.5)
sim.reset()
sim.runtime.advance(20.0)
print(sim.state.contacts)  # 0
```

- **To have it on the page,** put the class in a file in `src/pyssarv/driver/`.
- **`now`** is a [`View`](../src/pyssarv/driver/__init__.py): the scan, its hits as seen from the car, its speed and turning, and the size of the car.
- **It returns** a command and a `Drawing` for the [map](#draw-on-the-map), which may be empty.
- **For settings of its own,** give it a `Params` class, as [follow_wall_pid.py](../src/pyssarv/driver/follow_wall_pid.py) does.

### Add an assist method

Put a file in the folder of its kind, `braking/`, `steering/` or `recovery/` in `src/pyssarv/assist/`, with a class that has an `advise` method:

- **It gets** a [`Situation`](../src/pyssarv/assist/__init__.py): the LiDAR hits as seen from the car, its speed and turning, the command asked for, the size of the car, and where it is on which map.
- **It returns** an `Advice` and a `Drawing`. Advice can limit the speed, set the speed, or set the steering. Its `doing` is what the page says, and `unable` why it cannot help.
- **For steering,** an `angle` method is enough. It returns the angle, or `None` if the driver does well, and a `Drawing`.

[ittc.py](../src/pyssarv/assist/braking/ittc.py) is a short one to start from.

## Draw on the map

A module draws by writing a `Drawing` to a topic called `draw_<layer>`. The page adds the layer by itself.

```python
import numpy as np

from pyssarv.core import Module
from pyssarv.messages import CarState, Drawing, Shape


class Trail(Module):
    """A line behind the car."""

    inputs = {"true_state": CarState}
    outputs = {"draw_trail": Drawing}

    def __init__(self, params=None):
        super().__init__(params)
        self.points = []

    def step(self, inputs, now):
        if inputs["true_state"] is None:
            return None
        self.points = [*self.points[-200:], inputs["true_state"].pose[:2]]
        return {"draw_trail": Drawing((Shape("line", np.array(self.points), "orange"),))}


sim.runtime.add("trail", Trail)
sim.runtime.advance(1.0)
print(len(sim.runtime.read("draw_trail").value.shapes[0].points))  # 50
```

Dots can have a color each. Give them a `Scale` with a number per dot, and the page adds a key for it:

```python
from pyssarv.messages import Scale

points = np.array([(1.0, 2.0), (1.5, 2.0), (2.0, 2.0)])
speeds = Scale("Speed", np.array([0.5, 2.0, 4.5]), low=0.0, high=5.0, unit="m/s")
dots = Drawing((Shape("dots", points, speeds, 6.0),))
```

- A shape is `dots`, a `line`, an `area`, or a `mark`: a ring around each point, on top of all else.
- With `Drawing(shapes, from_car=True)`, points are seen from the middle of the rear axle, x forward and y left, and move along with the car.
