import signal
import socket
import subprocess
import sys
import urllib.request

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


def test_a_real_lidar_is_not_shown_while_real_wheels_turn(run):
    code, text = run("sim", "--stand", "--lidar")
    assert code == 1
    assert "--lidar leaves the motor alone" in text


def test_demo_runs_to_the_end(run, tmp_path):
    code, text = run("demo", "--seconds", "0.3")
    assert code == 0
    assert "square  running" in text
    assert "failed" not in text
    assert list(tmp_path.iterdir()) == []


def test_maps_are_generated_imported_and_listed(run, tmp_path):
    folder = ["--maps", str(tmp_path / "maps")]
    assert run("generate-map", *folder, "--seed", "4", "--name", "four")[0] == 0
    source = str(tmp_path / "maps" / "four" / "four.png")
    code, text = run("import-map", source, *folder, "--name", "copy", "--resolution", "0.05")
    assert code == 0
    assert "copy.yaml" in text
    code, text = run("maps", *folder)
    assert text.count("0.05 m per pixel") == 2
    code, text = run("generate-map", *folder, "--name", "four")
    assert (code, text) == (1, "error: there is already a map called 'four'\n")
    assert run("generate-map", *folder, "--width", "50")[0] == 1


def test_sim_reports_a_port_in_use(run, tmp_path):
    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        other.listen()
        port = str(other.getsockname()[1])
        code, text = run("sim", "--no-browser", "--port", port, "--maps", str(tmp_path / "none"))
    assert code == 1
    assert f"port {port} cannot be used" in text


def test_sim_serves_until_it_is_interrupted(tmp_path):
    command = [sys.executable, "-m", "pyssarv", "sim", "--no-browser", "--port", "0"]
    folders = ["--config", str(tmp_path / "config"), "--maps", str(tmp_path / "maps")]
    windows = sys.platform == "win32"
    flags = subprocess.CREATE_NEW_PROCESS_GROUP if windows else 0
    with subprocess.Popen(
        [*command, *folders], stdout=subprocess.PIPE, text=True, creationflags=flags
    ) as process:
        try:
            lines = [process.stdout.readline() for _ in range(3)]
            assert "http://localhost:" in lines[1]
            assert lines[2] == "Ctrl-C to quit.\n"
            with urllib.request.urlopen(lines[1].strip(), timeout=10) as page:
                assert page.status == 200
            process.send_signal(signal.CTRL_BREAK_EVENT if windows else signal.SIGINT)
            process.wait(10)
        finally:
            process.kill()
