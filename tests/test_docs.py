import re
from pathlib import Path

import pytest

DOCS = Path(__file__).parents[1] / "docs"


@pytest.fixture
def run_guide(tmp_path, monkeypatch, capsys):
    """Runs a guide's Python blocks as one script. Gives its text, names and printed lines."""
    monkeypatch.chdir(tmp_path)

    def run(name):
        path = DOCS / name
        text = path.read_text(encoding="utf-8")
        code = "\n".join(re.findall(r"```python\n(.*?)```", text, re.S))
        names = {"__name__": "guide"}
        exec(compile(code, str(path), "exec"), names)
        return text, names, capsys.readouterr().out.splitlines()

    return run


def test_the_core_guide_works_as_written(tmp_path, run_guide):
    text, names, (speed, throttle, faster, swapped, closest) = run_guide("core.md")
    assert abs(float(speed) - 3.0) < 0.2
    assert throttle == "{'throttle': 1.0}"
    assert abs(float(faster) - 5.0) < 0.2
    entry, value = swapped.split()
    assert entry == "proportional"
    assert 1.0 < float(value) < 2.0
    assert closest == "1.0"

    names["controller"].update()
    assert names["controller"].params.gain == 2.0
    saved = (tmp_path / "config" / "controller" / "proportional.toml").read_text()
    assert saved == re.search(r"```toml\n(# Steps.*?)```", text, re.S)[1]


def test_the_simulator_guide_works_as_written(run_guide):
    _, _, (speed, beams, contacts, points) = run_guide("simulator.md")
    assert abs(float(speed) - 1.5) < 0.05
    assert (beams, contacts, points) == ("1081", "0", "50")
