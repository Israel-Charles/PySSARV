import json
import re
import signal
import socket
import subprocess
import sys
import time
import urllib.request

import pytest
from websockets.sync.client import connect

from pyssarv import cli, compute
from pyssarv.car.fake import FakeCar
from pyssarv.car.vesc import protocol
from pyssarv.cli import main
from pyssarv.maps import TrackOptions, generate
from pyssarv.record.library import Library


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


def test_sim_serves_until_it_is_interrupted(tmp_path, monkeypatch):
    monkeypatch.delenv("SSH_CONNECTION", raising=False)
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


@pytest.mark.skipif(sys.platform == "win32", reason="Windows ends programs in another way")
@pytest.mark.parametrize("ending", ["SIGINT", "SIGTERM"])
def test_a_run_is_recorded_until_the_end(tmp_path, ending):
    command = [sys.executable, "-m", "pyssarv", "sim", "--no-browser", "--port", "0"]
    folders = [f"--{name}={tmp_path / name}" for name in ("config", "maps", "recordings")]
    with subprocess.Popen(
        [*command, *folders, "--record", "a test"], stdout=subprocess.PIPE, text=True
    ) as process:
        try:
            for line in process.stdout:
                if "Ctrl-C to quit" in line:
                    break
            library, end = Library(tmp_path / "recordings"), time.monotonic() + 20
            while not any(run.size > 20_000 for run in library.runs()):
                assert time.monotonic() < end
                time.sleep(0.05)
            process.send_signal(getattr(signal, ending))
            text = process.communicate(timeout=10)[0]
        finally:
            process.kill()
    (run,) = library.runs()
    assert (run.info.name, run.info.done, run.info.kind) == ("a test", True, "simulator")
    assert text == f"Recorded {tmp_path / 'recordings' / run.file}\n"


@pytest.mark.skipif(sys.platform == "win32", reason="Windows ends programs in another way")
@pytest.mark.parametrize("ending", ["SIGINT", "SIGTERM", "SIGHUP"])
def test_a_real_car_brakes_however_it_is_ended(tmp_path, monkeypatch, ending):
    monkeypatch.setenv("SSH_CONNECTION", "10.0.0.2 50000 10.0.0.1 22")
    command = [sys.executable, "-m", "pyssarv", "car", "--port", "0", "--config", str(tmp_path)]
    track = generate(TrackOptions(length=20.0, bends=0.0))
    with FakeCar(track, lidar_port=0, vesc_port=0) as real:
        (tmp_path / "vesc.toml").write_text(f'port = "{real.vesc.address}"\n')
        (tmp_path / "hokuyo.toml").write_text(f'address = "{real.lidar.address}"\n')
        with subprocess.Popen(command, stdout=subprocess.PIPE, text=True) as process:
            try:
                lines = []
                while not lines or "Ctrl-C to quit" not in lines[-1]:
                    lines.append(process.stdout.readline())
                port = lines[1].strip().rstrip("/").rpartition(":")[2]
                assert f"ssh -N -L {port}:localhost:{port} " in "".join(lines)
                assert "@10.0.0.1" in "".join(lines)
                _drive_forward(port, real)
                assert protocol.CURRENT not in real.vesc.received
                process.send_signal(getattr(signal, ending))
                process.wait(10)
            finally:
                process.kill()
        # It lets go of the motor once the wheels stand, and only then
        assert real.vesc.received[protocol.CURRENT] == 1
        assert abs(real.state.speed) < 0.1


def _drive_forward(port, real):
    """Release the car from a page, and leave it moving."""
    with connect(f"ws://localhost:{port}/link", ping_interval=None, max_size=None) as page:
        page.send(json.dumps({"key": "", "name": "test"}))
        page.send(json.dumps({"type": "call", "id": 1, "do": "hold", "with": {"held": False}}))
        end = time.monotonic() + 20
        while not re.search(rb'"held": ?false', page.recv(timeout=5)):
            assert time.monotonic() < end
        forward = {"type": "drive", "source": "keyboard", "throttle": 1, "steering": 0}
        while real.state.speed < 0.6:
            assert time.monotonic() < end
            page.recv(timeout=5)
            page.send(json.dumps(forward | {"active": True}))


def test_the_page_can_be_seen_from_where_the_terminal_is(monkeypatch):
    monkeypatch.setattr("getpass.getuser", lambda: "me")
    monkeypatch.delenv("SSH_CONNECTION", raising=False)
    assert cli._tunnel(8000) == ""
    monkeypatch.setenv("SSH_CONNECTION", "10.0.0.2 50000 10.0.0.1 2222")
    assert cli._tunnel(8000) == "ssh -N -L 8000:localhost:8000 -p 2222 me@10.0.0.1"
    assert not cli._has_screen()
