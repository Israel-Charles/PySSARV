# Recording

How to keep a run, watch it again, repeat it exactly, and see what other settings would have changed. It works the same in the [simulator](simulator.md) and on the [real car](car.md). The Python examples run in order, as one script.

**Contents:** [Record](#record) · [Options](#options) · [What is recorded](#what-is-recorded) · [The Runs page](#the-runs-page) · [Repeat exactly](#repeat-exactly) · [Try again from here](#try-again-from-here) · [From the car to a laptop](#from-the-car-to-a-laptop) · [In the terminal](#in-the-terminal) · [Use it from Python](#use-it-from-python) · [The file](#the-file) · [Limits](#limits)

---

```mermaid
flowchart LR
    M["Every module"] -- "what it read, wrote and remembers" --> R["Recorder"]
    R -- "the last 2 minutes" --> K["Memory"]
    R -- "Record" --> F["One file per run"]
    K -- "Save last 2 min" --> F
    F --> P["Runs page: watch"]
    F --> A["Repeat exactly"]
    F --> T["Try again from here"]
    T -- "a new run" --> F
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
| Try again | [Another driver or other settings](#try-again-from-here) from the moment that is shown |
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
- Several people can watch different runs. With the [watch key](simulator.md#other-devices), one can look. To name, repeat, delete or try a run again takes the control key.
- **A real car does not know where it is,** so its path is worked out from its speed and turning. It drifts: after a lap, the path does not end where it began.

## Repeat exactly

A repeat builds every module again, gives it back what it remembered, and lets it do the same steps with the same inputs. Then it compares every value with the recording.

- **Identical** means that the recording holds all that made the car do what it did.
- Otherwise it names the first value that differs. That happens after a change in the code, and can happen on another kind of processor or with other versions of Python and NumPy, which round the last digit differently.
- On a real car, the VESC, the LiDAR and the gamepad are played back, and nothing is sent to them. The driver, the assists, the odometry and `control` work again.
- It runs in a process of its own at low priority, so it does not disturb a car that drives.

## Try again from here

What would another driver, or another value, have done at that moment?

1. Open a run, and pause where you want to change something.
2. Press **Try again from here**, below the map.
3. Change what you want: the method, the mode of an assist, any value. The controls are those under **Tune**. **Changes** lists what is different from the recording.
4. Press **Try again**. The result is a run of its own, and opens over what happened.

| Setting | Choices |
|---|---|
| After that | People do what they did then, or the driver drives alone. *Alone* leaves out what was pressed, tuned and reset later |
| Length | The rest of the recording, a time, or a number of laps |

**Gray is what happened, and orange is the try:** the path, the car, and the lines for speed and steering below the map. **Moments** lists where the two part. A click on one goes there. What happened can be hidden under **Layers**.

### What it can tell

| | Simulator | Real car |
|---|---|---|
| Runs again | Everything, also the car, the walls and the LiDAR | The driver, the assists, `control` and the odometry |
| Stays as recorded | What people did, unless the driver drives alone | What the LiDAR, the motor and the IMU measured |
| Shows | The other path, with its laps and contacts | What would have been asked for, and where that leads in the next second |
| Can go on after the recording | Yes, for up to 10 minutes | No |

**On a real car, each moment stands for itself.** Had the car turned elsewhere, its LiDAR would have seen something else, and that was not recorded. So the car stays on the path it took, and two curves show the next second: with what was asked for then, and with what would be now. They come from the size and the steering limit of the car, and know nothing of slipping tires.

Good questions for a recording of the real car:

- **Would the brakes have come earlier?** Raise `reaction` or `margin` of the brake assist, or choose its other method. The list has each moment at which an assist steps in now and did not then, or the other way around.
- **Where do two drivers disagree?** Choose the other method. The list has the moments with the largest differences in steering and speed.
- **What would the driver have done while I drove by hand?** Choose **the driver drives alone**.

### Good to know

- **Without a change, everything comes out as it was recorded.** So what differs comes from your change.
- **You can try again and again.** Under **Try again**, a tried run keeps its changes and its moment, so that you only change the next value.
- A change that was made later in the recording still counts, except for a module that you changed.
- **If the LiDAR or the VESC was silent,** the driver had nothing to go by and asked for a stop. The page says so.
- The recording needs what a repeat needs, see [What is recorded](#what-is-recorded). The recording itself stays as it is.
- Nothing is sent to a VESC, a LiDAR or a gamepad, and a car that drives meanwhile is not disturbed.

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
| `pyssarv runs try NAME --from 6 --set driver.speed=1.5` | [Tries it again](#try-again-from-here) from 6 s on, and prints what is different |

`try` also takes these, and `--switch` and `--set` as often as needed:

| Option | Example |
|---|---|
| `--switch` | `--switch driver=disparity_extender` |
| `--set` | `--set brake_assist.mode=on` |
| `--alone` | The driver drives, without what people did |
| `--for`, `--laps` | `--for 30` seconds, or `--laps 3` |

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

From 10 s on, with another speed:

```python
from pyssarv.record.again import Other, try_again
from pyssarv.record.measure import compare

tried = try_again(path, 10.0, {"driver": Other(params={"speed": 1.5})})
print(tried.changes)  # ['driver: speed 2 → 1.5']
with Recording(path) as before, Recording(tried.path) as now:
    for row in compare(before, now).rows:
        if row.name == "Average speed":
            print(f"{row.before:.1f} then, {row.now:.1f} now")  # 3.0 then, 1.5 now
```

- `Other("disparity_extender")` takes another method, and `alone=True` leaves people out. `seconds` and `laps` say how long.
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
- On a real car, a try shows decisions, not where the car would have ended up. [Why](#what-it-can-tell).
- When a group was left out for a while, a repeat skips that part and goes on after it.
