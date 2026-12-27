# PySSARV
Python - Small-Scale Autonomous Racing Vehicles

A Python-based autonomous driving stack for Small-Scale Autonomous Racing Vehicles.

## Try it

Needs Python 3.11 or newer on macOS, Windows or Linux.

```sh
git clone https://github.com/Israel-Charles/pyssarv.git
cd pyssarv
python -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e ".[fast]"
pyssarv sim
```

The simulator opens in your browser. Drive with <kbd>W</kbd> <kbd>A</kbd> <kbd>S</kbd> <kbd>D</kbd> or a gamepad.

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

```sh
pip install -e ".[fast,dev]"
pytest
ruff check . && ruff format .
```

## Documentation

- [Simulator](docs/simulator.md): the page, maps, vehicle models, and access from other devices
- [Core runtime](docs/core.md): write a module, tune it and swap it while it runs
- [Plan of action](docs/plan.md): where the project is going, and the options for each part
