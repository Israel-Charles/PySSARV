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
pyssarv demo
```

The demo runs two modules, then retunes one and swaps it for another without stopping.

| Command | What it does |
|---|---|
| `pyssarv demo` | Runs the demo |
| `pyssarv list` | Lists the components available and their parameters |
| `pyssarv info` | Shows versions, and whether NumPy or numba is in use |

`fast` adds [numba](https://numba.pydata.org), which speeds up the heavy maths. It is optional. On an Intel Mac it needs Python 3.13 or older.

## Develop

```sh
pip install -e ".[fast,dev]"
pytest
ruff check . && ruff format .
```

## Documentation

- [Core runtime](docs/core.md): write a module, tune it and swap it while it runs
- [Plan of action](docs/plan.md): where the project is going, and the options for each part
