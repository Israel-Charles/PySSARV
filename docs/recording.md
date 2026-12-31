# Recording

How to keep a run, watch it again, and repeat it exactly. It works the same in the [simulator](simulator.md) and on the [real car](car.md). The Python examples run in order, as one script.

**Contents:** [Record](#record) · [Options](#options) · [What is recorded](#what-is-recorded) · [The Runs page](#the-runs-page) · [Repeat exactly](#repeat-exactly) · [From the car to a laptop](#from-the-car-to-a-laptop) · [In the terminal](#in-the-terminal) · [Use it from Python](#use-it-from-python) · [The file](#the-file) · [Limits](#limits)

---

```mermaid
flowchart LR
    M["Every module"] -- "what it read, wrote and remembers" --> R["Recorder"]
    R -- "the last 2 minutes" --> K["Memory"]
    R -- "Record" --> F["One file per run"]
    K -- "Save last 2 min" --> F
    F --> P["Runs page: watch"]
    F --> A["Repeat exactly"]
    F --> N["Python: NumPy columns"]
```

## Record

| To | On the page | On the gamepad of the car |
|---|---|---|
| Record, and end it | **Record**, or <kbd>Y</kbd> | Y or Triangle |
| Save what just happened, though nothing was being recorded | **Save last 2 min** | |
| Note a moment, to find it again | **Mark**, or <kbd>M</kbd> | X or Square |

- `pyssarv sim --record` and `pyssarv car --record` record from the first moment until the end. A name can follow: `--record "new tires"`.
- Nothing is written to the disk until you record or save. The last minutes are only kept in memory.
- Name, note and a mark with words are under the **Record** tab. Name and note can also be changed later.
- The files go to `recordings/`, in the folder you start PySSARV from. `--recordings` takes another one.

## Options

They are under the **Record** tab. **Save** keeps them in `config/recording.toml`, and a preset keeps a set of them under a name.

| Option | Default | |
|---|---|---|
| `keep_last` | On | Keeps the latest minutes in memory for **Save last** |
| `keep_last_for` | 120 s | How much that is, from 10 s to 10 minutes. Two minutes take about 30 MB of memory |
| `leave_out` | Nothing | What is not recorded. The switches below the options set it |
| `stop_after_laps`, `stop_after` | 0, never | Ends the recording by itself, so that runs are equally long |
| `stop_after_crash` | Off | Ends it 2 s after the car touched a wall |
| `leave_free` | 2 GB | Ends it before the disk is fuller than that |

## What is recorded

Everything, at first. Each group has a switch, and opens to show a switch for each of its topics. The page measures the size of each while you drive.

| Group | Holds | About, per minute | Without it |
|---|---|---|---|
| **Driving** | Where the car is, who drives, and what everyone asks for | 1 MB | The player cannot show the car |
| **Motor and sensors** | Motor, battery, IMU, odometry, gamepad, and the state of each device | 0.5 MB, on a real car | A real car cannot be repeated |
| **LiDAR** | Every scan | 4 MB | A real car cannot be repeated. The simulator works the scans out again |
| **Drawings** | What the driver and the assists drew | 2 to 6 MB | The player does not show them. A repeat works |
| **For repeating** | What each module read and remembered | 0.4 MB | It can be watched, but not repeated |

- The map, the size of the car, all settings, their changes, and your marks are always recorded.
- The page says so before you record, if a run could not be repeated like this.
- A module of your own is recorded too, without changing anything.

## The Runs page

**Runs** in the top bar opens it beside the driving page. `pyssarv runs` opens it alone, without a car.

| Part | What it does |
|---|---|
| Runs | All recordings. Filter them by words from the name, map, driver or note, and sort them |
| This run | Name, note, **Repeat exactly**, **Delete**, what happened and when, and all settings |
| Layers | What the map shows, and the keys |
| Player | Play, one step, 0.1 to 8 times the speed. Press or drag on the timeline to go anywhere. Its gray area is the speed of the car |

| Key | Does |
|---|---|
| <kbd>Space</kbd> | Play, pause |
| <kbd>←</kbd> <kbd>→</kbd> | One step. With Shift, one second |
| <kbd>N</kbd> | To the next mark, wall contact, lap or change. With Shift, back |
| <kbd>Home</kbd> <kbd>End</kbd> | To the start, to the end |

- The [views](simulator.md#views) and their keys are those of the driving page.
- A run can be opened while it is being recorded. **Load the rest** gets what came later.
- Several people can watch different runs. With the [watch key](simulator.md#other-devices), one can look. To name, repeat or delete a run takes the control key.
- **A real car does not know where it is,** so its path is worked out from its speed and turning. It drifts: after a lap, the path does not end where it began.

## Repeat exactly

A repeat builds every module again, gives it back what it remembered, and lets it do the same steps with the same inputs. Then it compares every value with the recording.

- **Identical** means that the recording holds all that made the car do what it did.
- Otherwise it names the first value that differs. That happens after a change in the code, and can happen on another kind of processor or with other versions of Python and NumPy, which round the last digit differently.
- On a real car, the VESC, the LiDAR and the gamepad are played back, and nothing is sent to them. The driver, the assists, the odometry and `control` work again.
- It runs in a process of its own at low priority, so it does not disturb a car that drives.

## From the car to a laptop

Watch on the car's own page through the [SSH tunnel](car.md#from-a-laptop), or copy the files. On the laptop, in its `pyssarv` folder:

```sh
scp "me@car:pyssarv/recordings/*.mcap" recordings/     # with your user name and the car's address
pyssarv runs
```

Make the folder first if it is not there: `mkdir recordings`.

## In the terminal

| Command | What it does |
|---|---|
| `pyssarv runs` | Opens the Runs page |
| `pyssarv runs list` | Lists the recordings with their length, driver, laps and contacts |
| `pyssarv runs repeat NAME` | Repeats one, and says whether every value came out the same. `NAME` is a file or the name of a run |

## Use it from Python

```python
from pyssarv.maps import TrackOptions, generate
from pyssarv.sim import Simulation

sim = Simulation(generate(TrackOptions(seed=7)))
driver = sim.runtime.slots["driver"]
driver.switch("follow_gap")
driver.tune(mode="on")

path = sim.recorder.start("first try", note="on a new track")
sim.runtime.advance(10.0)
sim.recorder.mark("faster from here")
driver.tune(speed=3.0)
sim.runtime.advance(10.0)
sim.recorder.stop()
```

`Recording` reads a file. A topic without arrays comes as columns, and the others value by value:

```python
from pyssarv.record.recording import Recording

with Recording(path) as recording:
    print(recording.info.name, recording.info.contacts)  # first try 0
    state = recording.table("true_state")
    faster = state["time"] > 12.0
    print(state["speed"][~faster].max() < state["speed"][faster].max())  # True
    print(state["pose.x"].size)  # 2000, one for each step of the physics
    scans = [one.value.ranges.min() for one in recording.values("scan")]
    print(len(scans))  # 800
    marks = [event for event in recording.events() if event["kind"] == "mark"]
    print(marks[0]["text"], marks[0]["now"])  # faster from here 10.0
```

The same file, repeated:

```python
from pyssarv.record.repeat import Repeat

with Recording(path) as recording:
    print(Repeat(recording).run().identical)  # True
```

- `sim.recorder.save_last()` saves the latest minutes. Call `sim.recorder.wake()` first, to begin keeping them.
- `sim.recorder.tune(leave_out="drawings", stop_after_laps=3)` sets the options.
- `recording.types` names the topics with the type of each.
- `Library("recordings").runs()` from `pyssarv.record.library` lists a folder.

## The file

One [MCAP](https://mcap.dev) file per run, named after the date, the map and the driver, such as `2026-12-31_14-05-12_easy_follow_gap.mcap`.

- **Other MCAP tools** can read every topic without arrays, as JSON. Scans, drawings and what is for repeating are in a compact format of PySSARV.
- **Scans lose nothing.** Drawings are rounded to 1 mm.
- **After a crash of the program or an empty battery,** everything up to about the last second is still there.
- **A file from someone else is safe to open.** Reading it runs nothing from it.

## Limits

- A full or slow disk ends the recording, not the drive. The page says so.
- Recording takes 5 to 10% of a processor core, and so does keeping the last minutes. On a laptop from 2020 (Intel Core i7-1068NG7), the latest 1% of the steps came no later than without it. The **Timing** panel shows how it is on yours.
- A module that remembers something that cannot be stored, such as an open file, begins without it in a repeat. The result names it.
- When a group was left out for a while, a repeat skips that part and goes on after it.
