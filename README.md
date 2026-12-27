# PySSARV
Python - Small-Scale Autonomous Racing Vehicles

A Python-based autonomous driving stack for Small-Scale Autonomous Racing Vehicles.

## Install

Needs Python 3.11 or newer on macOS, Windows or Linux. In a new folder:

```sh
python -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install "pyssarv[fast] @ https://github.com/Israel-Charles/pyssarv/releases/download/v0.1.0/pyssarv-0.1.0-py3-none-any.whl"
pyssarv sim
```

The simulator opens in your browser, on a generated track. Drive with <kbd>W</kbd> <kbd>A</kbd> <kbd>S</kbd> <kbd>D</kbd> or a gamepad, or [with your own algorithm](docs/simulator.md#drive-with-your-own-algorithm).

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

- [Guides](guides/README.md): how the parts work, with pictures and experiments: [emergency braking](guides/emergency_braking.md), [steering assistance](guides/steering_assist.md), [recovery after a crash](guides/recovery.md), and [all of them together](guides/all_together.md)
- [Simulator](docs/simulator.md): the page, driver assists, maps, physics models, and access from other devices
- [Core runtime](docs/core.md): write a module, tune it and swap it while it runs
- [Plan of action](docs/plan.md): where the project is going, and the options for each part
- [Releasing](docs/releasing.md): how a version is made
