import pytest

from pyssarv import compute
from pyssarv.cli import main


@pytest.fixture
def run(tmp_path, capsys):
    def run(*args):
        code = main([args[0], "--config", str(tmp_path), *args[1:]])
        output = capsys.readouterr()
        return code, output.out + output.err

    yield run
    compute.use_backend("auto")


def test_info_reports_the_backend_from_the_flag_or_the_setting(run, tmp_path):
    (tmp_path / "pyssarv.toml").write_text('backend = "numpy"\n')
    code, text = run("info")
    assert code == 0
    assert "backend  numpy" in text
    if compute.numba_problem() is None:
        assert "backend  numba" in run("info", "--backend", "numba")[1]


def test_a_bad_setting_is_one_clear_line(run, tmp_path):
    (tmp_path / "pyssarv.toml").write_text('backend = "gpu"\n')
    code, text = run("info")
    assert code == 1
    assert text.startswith("error: ")
    assert "pyssarv.toml: backend: " in text
    assert text.count("\n") == 1


def test_list_shows_every_signal(run):
    code, text = run("list")
    assert code == 0
    assert "sine: A smooth wave." in text
    assert "frequency = 0.5 Hz [0 to 10]  Repeats per second." in text


def test_demo_runs_to_the_end(run, tmp_path):
    code, text = run("demo", "--seconds", "0.3")
    assert code == 0
    assert "square  running" in text
    assert "failed" not in text
    assert list(tmp_path.iterdir()) == []
