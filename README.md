# PySSARV
Python - Small-Scale Autonomous Racing Vehicles

A Python-based autonomous driving stack for Small-Scale Autonomous Racing Vehicles.

## What it needs

| | Minimum | Recommended |
|---|---|---|
| **System** | macOS, Windows or Linux, 64-bit | The same |
| **Processor** | 2 cores | 4 cores |
| **Memory** | 4 GB | 8 GB |
| **Free disk space** | 500 MB | 1 GB, with room for maps |
| **Python** | 3.11 | 3.13 |
| **numba** | Not needed for driving, by hand or with a driver, and with or without braking assistance | Yes, for all assists at once and for speeding time up |
| **Browser** | A current version of Chrome. Others were not tried | The same |

No graphics card is needed, and no internet once it is installed.

<details>
<summary>Where these numbers come from</summary>

Measured on a laptop from 2020 (Intel Core i7-1068NG7, 4 cores) while driving on ICRA 2025, with the page open in Chrome:

| | Simulator | Browser | Rates |
|---|---|---|---|
| All assists, with numba | 55% of a core, 150 MB | 70% of a core, 490 MB | All kept |
| The same, while two of the four cores are busy with something else | 55%, 150 MB | 70%, 490 MB | All kept |
| Braking only, without numba, two cores busy | 50%, 100 MB | 65%, 480 MB | All kept |
| All assists, without numba | 110%, 90 MB | 70%, 480 MB | The LiDAR falls from 40 to 34 Hz, and steering assistance from 100 to 83 Hz |

A driver adds 5 to 8% of a core. The minimum follows from these numbers, and was not tried on such a computer. The **Timing** panel of the page shows how well yours keeps up. If it falls behind, install numba, switch off an assist, or lower `beams` under **Tune**, `lidar`.

</details>

## Install

In a new folder:

```sh
python -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install "pyssarv[fast] @ https://github.com/Israel-Charles/pyssarv/releases/download/v0.3.0/pyssarv-0.3.0-py3-none-any.whl"
pyssarv sim
```

The simulator opens in your browser, on a generated track. Drive with <kbd>W</kbd> <kbd>A</kbd> <kbd>S</kbd> <kbd>D</kbd> or a gamepad, or [with your own algorithm](docs/simulator.md#drive-with-your-own-algorithm). Or press <kbd>G</kbd>, and a [driver](guides/README.md#reactive-driving) does it: along a wall, through the gaps, or pushed by everything near it. [Assists](guides/README.md#safety) for braking, steering and getting out of a crash can be switched on beside the map.

- Maps and settings are kept in the folder you start it from, in `maps/` and `config/`. The ICRA 2025 map is in the source code zip of each release: copy its `maps/` folder into yours.
- Every version stays [available](https://github.com/Israel-Charles/pyssarv/releases), and the [changelog](CHANGELOG.md) says what each one adds. To stay on one, keep its number in the command above.

| Command | What it does |
|---|---|
| `pyssarv sim` | Runs the simulator. `--share` opens it to other devices, with a key |
| `pyssarv maps` | Lists the maps in `maps/` |
| `pyssarv generate-map` | Makes a random track |
| `pyssarv import-map` | Copies a map from a ROS or F1TENTH map file, or from an image |
| `pyssarv demo` | Shows modules being retuned and swapped, in the terminal |
| `pyssarv list` | Lists the components available and their parameters |
| `pyssarv info` | Shows versions, and whether NumPy or numba is in use |

`fast` adds [numba](https://numba.pydata.org), which speeds up the heavy math. It is optional. On an Intel Mac it needs Python 3.13 or older.

## Develop

`main` holds the newest work, which may not be released yet. Now that is:

- **The [real car](docs/car.md):** finding and checking its VESC, its Hokuyo LiDAR and a gamepad, seeing through the LiDAR on the page, and driving it on a stand and on the floor, from a laptop.
- **[Recording](docs/recording.md):** keeping a run of the simulator or the car, watching it again on a page of its own, repeating it exactly, and trying any moment again with another driver or other settings.

| Command, on `main` only | What it does |
|---|---|
| `pyssarv check` | Finds and reads the parts of a car, and says what to do about each problem. Nothing moves |
| `pyssarv vesc` | Shows the settings stored in a VESC. `set` stores what a car needs, `backup`, `compare` and `restore` keep them in files |
| `pyssarv car` | Drives a real car, while somebody holds a button. `--fake` tries the same without moving anything |
| `pyssarv sim --lidar` | Shows on the page what a real LiDAR sees, and what the driver would do. Nothing moves |
| `pyssarv sim --stand` | Turns the wheels of a real car on a stand, while it drives on a simulated track |
| `pyssarv runs` | Opens the page with the recorded runs. `list` shows them in the terminal, `repeat` runs one again and compares every value, and `try` does it with other settings |
| `pyssarv fake` | A pretend VESC and LiDAR with a simulated car behind them, to try the software of a car without one |

```sh
git clone https://github.com/Israel-Charles/pyssarv.git
cd pyssarv
python -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e ".[fast,dev]"
pytest
ruff check . && ruff format .
```

## Documentation

- [Guides](guides/README.md): how the parts work, with pictures and experiments
  - **Safety:** [emergency braking](guides/safety/emergency_braking.md), [steering assistance](guides/safety/steering_assist.md), [recovery after a crash](guides/safety/recovery.md), and [all of them together](guides/safety/all_together.md)
  - **Reactive driving:** [following a wall](guides/reactive/wall_following.md), [following gaps](guides/reactive/following_gaps.md), and the [potential field](guides/reactive/potential_field.md)
- [Simulator](docs/simulator.md): the page, drivers, assists, maps, physics models, and access from other devices
- [Real car](docs/car.md): connecting a VESC, a Hokuyo LiDAR and a gamepad, checking them, and driving
- [Recording](docs/recording.md): keeping runs, watching them, repeating them exactly, trying a moment again with other settings, and reading them in Python
- [Core runtime](docs/core.md): write a module, tune it and swap it while it runs
- [Plan of action](docs/plan.md): where the project is going, and the options for each part
- [Releasing](docs/releasing.md): how a version is made

## References and Credits

- https://roboracer.ai/
- https://github.com/f1tenth/f1tenth_gym_ros
- https://github.com/f1tenth/f1tenth_system
- https://github.com/airacer-ucf/blaze_racer
- https://github.com/Noce99/AuRoRus
- https://f1tenth-coursekit.readthedocs.io
- https://airacer-ucf.github.io/workshops
- https://single-market-economy.ec.europa.eu/news/mandatory-drivers-assistance-systems-expected-help-save-over-25000-lives-2038-2024-07-05_en
- https://www.iihs.org/research-areas/advanced-driver-assistance
- https://saemobilus.sae.org/content/j3016_202104
- https://docs.nav2.org/behavior_trees/overview/detailed_behavior_tree_walkthrough.html
- https://courses.cs.washington.edu/courses/cse478/26sp/lectures/Lecture11_PurePursuit.pdf
- https://www.nathanotterness.com/2019/04/the-disparity-extender-algorithm-and.html
- https://research.itu.edu.tr/en/publications/a-novel-obstacle-avoidance-algorithm-follow-the-gap-method/
- https://ykoren.engin.umich.edu/wp-content/uploads/sites/122/2014/05/4-Potential-Field-Methods-and-Their-Inherent-Limitations-for-Mobile-Robot-Navigation.19853.pdf
- https://doi.org/10.1177/027836498600500106
- https://en.wikipedia.org/wiki/Maze-solving_algorithm#Hand-on-wall_rule
- https://iroboteducation.github.io/create3_docs/api/wall-follow/
- https://github.com/vedderb/bldc
- https://github.com/vedderb/vesc_tool
- https://f1tenth.readthedocs.io/en/main/getting_started/firmware/firmware_vesc.html
- https://www.ai.uni-bremen.de/wiki/_media/software/ust-10lx_specification.pdf
- https://www.ai.uni-bremen.de/wiki/_media/software/ust-10lx_20lx_scip_specifications_c-42-04076.pdf
- https://github.com/puddly/serialx
- https://docs.astral.sh/uv
- https://docs.kernel.org/input/gamepad.html
- https://android.googlesource.com/platform/frameworks/base/+/refs/heads/main/data/keyboards
- https://modemmanager.org/docs/modemmanager/port-and-device-detection/
- https://mcap.dev/spec
- https://github.com/foxglove/mcap
- https://github.com/facebook/zstd
- https://github.com/indygreg/python-zstandard
