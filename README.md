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
| **numba** | Not needed for driving, with or without braking assistance | Yes, for all assists at once and for speeding time up |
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

The minimum follows from these numbers, and was not tried on such a computer. The **Timing** panel of the page shows how well yours keeps up. If it falls behind, install numba, switch off an assist, or lower `beams` under **Tune**, `lidar`.

</details>

## Install

In a new folder:

```sh
python -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install "pyssarv[fast] @ https://github.com/Israel-Charles/pyssarv/releases/download/v0.2.0/pyssarv-0.2.0-py3-none-any.whl"
pyssarv sim
```

The simulator opens in your browser, on a generated track. Drive with <kbd>W</kbd> <kbd>A</kbd> <kbd>S</kbd> <kbd>D</kbd> or a gamepad, or [with your own algorithm](docs/simulator.md#drive-with-your-own-algorithm). [Assists](guides/README.md) for braking, steering and getting out of a crash can be switched on beside the map.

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

`main` holds the newest work, which may not be released yet.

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

- [Guides](guides/README.md): how the parts work, with pictures and experiments: [emergency braking](guides/emergency_braking.md), [steering assistance](guides/steering_assist.md), [recovery after a crash](guides/recovery.md), [all of them together](guides/all_together.md), [following a wall](guides/wall_following.md), [following gaps](guides/following_gaps.md), and the [potential field](guides/potential_field.md)
- [Simulator](docs/simulator.md): the page, drivers, assists, maps, physics models, and access from other devices
- [Core runtime](docs/core.md): write a module, tune it and swap it while it runs
- [Plan of action](docs/plan.md): where the project is going, and the options for each part
- [Releasing](docs/releasing.md): how a version is made
