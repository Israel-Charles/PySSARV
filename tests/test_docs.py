import re
from pathlib import Path

GUIDE = Path(__file__).parents[1] / "docs" / "core.md"


def test_the_guide_works_as_written(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    text = GUIDE.read_text(encoding="utf-8")
    code = "\n".join(re.findall(r"```python\n(.*?)```", text, re.S))
    names = {"__name__": "guide"}
    exec(compile(code, str(GUIDE), "exec"), names)

    speed, throttle, faster, swapped, closest = capsys.readouterr().out.splitlines()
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
