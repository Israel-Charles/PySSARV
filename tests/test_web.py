import dataclasses
import json
import os
import re
import socket
import threading
import time
import urllib.error
import urllib.request
from contextlib import ExitStack
from pathlib import Path

import numpy as np
import pytest
from websockets.exceptions import ConnectionClosed, InvalidStatus
from websockets.sync.client import connect

from pyssarv.car.drive import Car
from pyssarv.car.fake import FakeCar
from pyssarv.car.look import Look
from pyssarv.car.stand import Stand
from pyssarv.core import ConfigError, ConfigStore
from pyssarv.maps import TrackOptions, generate
from pyssarv.record.recording import Recording
from pyssarv.sim import Simulation
from pyssarv.web import server
from pyssarv.web.access import Access, Keys, load_keys
from pyssarv.web.server import Page
from pyssarv.web.serving import listen, make_server
from pyssarv.web.wire import pack

KEYS = Keys(watch="only-watching", control="may-drive-too")


def unpack(data):
    """What link.js does."""
    length = int.from_bytes(data[:4], "little")
    content = json.loads(data[4 : 4 + length])
    start = 4 + length
    assert start % 4 == 0
    types = {"f4": "<f4", "u1": "u1", "u2": "<u2", "i2": "<i2"}
    arrays = [
        np.frombuffer(data, types[kind], size, start + offset)
        for offset, size, kind in content["arrays"]
    ]

    def fill(value):
        if isinstance(value, dict):
            if "array" in value:
                return arrays[value["array"]]
            return {key: fill(item) for key, item in value.items()}
        return [fill(item) for item in value] if isinstance(value, list) else value

    return fill(content["message"])


def test_messages_survive_packing():
    message = {
        "text": "Zürich",
        "nested": [{"bytes": np.arange(5, dtype=np.uint8)}, None, 1.5],
        "floats": np.array([0.5, -2.0]),
        "empty": np.zeros(0),
    }
    back = unpack(pack(message))
    assert back["text"] == "Zürich"
    assert back["nested"][0]["bytes"].tolist() == [0, 1, 2, 3, 4]
    assert back["nested"][1:] == [None, 1.5]
    assert back["floats"].tolist() == [0.5, -2.0]
    assert back["empty"].size == 0


def test_only_our_own_page_may_connect():
    alone, shared = Access(), Access(KEYS)
    assert alone.allows("localhost:8000", "http://localhost:8000")
    assert alone.allows("127.0.0.1:8000", None)
    assert not alone.allows("localhost:8000", "http://evil.example")
    assert not alone.allows("evil.example:8000", "http://evil.example:8000")
    assert shared.allows("192.168.1.7:8000", "http://192.168.1.7:8000")
    assert not shared.allows("192.168.1.7:8000", "http://192.168.1.8:8000")


def test_keys_decide_the_role():
    assert Access().role("") == "control"
    access = Access(KEYS)
    assert access.role("may-drive-too") == "control"
    assert access.role("only-watching") == "watch"
    assert access.role("") is None
    assert access.role("schlüssel") is None


def test_keys_are_made_once_and_kept_private(tmp_path):
    keys = load_keys(tmp_path)
    assert load_keys(tmp_path) == keys
    assert keys.watch != keys.control
    assert len(keys.control) >= 20
    if os.name == "posix":
        assert (tmp_path / "keys.toml").stat().st_mode & 0o077 == 0


def test_own_keys_need_four_characters(tmp_path):
    file = tmp_path / "keys.toml"
    file.write_text('watch = "1234"\ncontrol = "blue"\n')
    assert load_keys(tmp_path) == Keys(watch="1234", control="blue")
    for text in ('watch = "123"\ncontrol = "blue"\n', 'watch = 1234\ncontrol = "blue"\n'):
        file.write_text(text)
        with pytest.raises(ConfigError, match="4 characters"):
            load_keys(tmp_path)


class Visitor:
    """A page without a browser."""

    def __init__(self, link, key):
        self.link = link
        self.latest = {}
        self._replies = {}
        self._calls = 0
        link.send(json.dumps({"key": key, "name": "test"}))

    def wait(self, kind, found=lambda message: True, seconds=8.0):
        end = time.perf_counter() + seconds
        while time.perf_counter() < end:
            message = unpack(self.link.recv(timeout=seconds))
            self.latest[message["type"]] = message
            if message["type"] == "reply":
                self._replies[message["id"]] = message
            if message["type"] == kind and found(message):
                return message
        raise AssertionError(f"no such {kind} in {seconds} s, last: {self.latest.get(kind)}")

    def ask(self, action, **details):
        """Ask for something. Returns the problem, or `None`."""
        self._calls += 1
        self.link.send(
            json.dumps({"type": "call", "id": self._calls, "do": action, "with": details})
        )
        return self.wait("reply", lambda reply: reply["id"] == self._calls).get("error")

    def drive(self, throttle, steering=0.0, active=True, driver=False):
        message = {"type": "drive", "source": "keyboard", "throttle": throttle, "driver": driver}
        self.link.send(json.dumps(message | {"steering": steering, "active": active}))

    def drive_until(self, found, throttle=1.0):
        def step(frame):
            self.drive(throttle)
            return found(frame["state"])

        return self.wait("frame", step)["state"]


@pytest.fixture
def serve(tmp_path):
    """Starts a server, and gives a function that opens a page on it."""
    with ExitStack() as cleanup:

        def start(access=None, kind=Simulation):
            store = ConfigStore(tmp_path / "config")
            sim = kind(generate(TrackOptions(seed=1)), store=store, maps=tmp_path / "maps")
            listening = cleanup.enter_context(listen("127.0.0.1", 0))
            port = listening.getsockname()[1]
            web = make_server(Page(sim, access or Access(), "blue car").app)
            thread = threading.Thread(target=web.run, kwargs={"sockets": [listening]}, daemon=True)
            cleanup.enter_context(sim.runtime)
            thread.start()

            def finish():
                web.should_exit = True
                thread.join(5)
                assert not thread.is_alive()

            cleanup.callback(finish)

            def visit(key="", **options):
                address = f"ws://localhost:{port}/link"
                # Pings run in a thread that also waits for the link to end. Before Python 3.13,
                # two threads that wait for the same one can fail with "release unlocked lock".
                options |= {"ping_interval": None, "max_size": None, "close_timeout": 0.5}
                link = connect(address, **options)
                visitor = Visitor(cleanup.enter_context(link), key)
                visitor.sim = sim
                return visitor

            visit.sim, visit.port = sim, port
            return visit

        start.folder = tmp_path / "config"
        start.folder.mkdir()
        yield start


def test_the_page_gets_everything_it_draws(serve):
    page = serve()()
    setup = page.wait("setup")
    assert (setup["name"], setup["role"]) == ("blue car", "control")
    assert set(setup["families"]["physics"]) == {"kinematic", "single_track"}
    track = page.wait("track")
    assert bytes(track["image"][:4]) == b"\x89PNG"
    assert track["width"] * track["resolution"] > 5
    frame = page.wait("frame", lambda frame: "lidar" in frame["layers"])
    hits = frame["layers"]["lidar"][0]
    assert hits["points"].size > 1000
    assert hits["color"]["values"].size == hits["points"].size / 2
    status = page.wait("status", lambda status: status["modules"][5]["steps"] > 20)
    assert [module["slot"] for module in status["modules"]] == [
        "car_specs",
        "control",
        "driver",
        "steer_assist",
        "brake_assist",
        "recovery",
        "physics",
        "lidar",
    ]
    assert status["modules"][5]["starts"].size > 5
    assert status["driver"] == setup["you"]


def test_real_wheels_are_held_when_the_page_is_closed(serve):
    (serve.folder / "vesc.toml").write_text('port = "tcp://127.0.0.1:1"\n')
    visit = serve(kind=Stand)
    page = visit()
    assert page.wait("setup")["real"] == ["wheels"]
    frame = page.wait(
        "frame", lambda frame: frame["wheels"]["problem"] not in ("", "looking for it")
    )
    assert frame["control"]["held"]
    assert not frame["wheels"]["ready"]
    assert "real time" in page.ask("speed", value=2)
    assert page.ask("hold", held=False) is None
    page.wait("frame", lambda frame: not frame["control"]["held"])
    page.link.close()
    end = time.perf_counter() + 5
    while not visit.sim.runtime.read("control").value.held:
        assert time.perf_counter() < end
        time.sleep(0.01)


def test_a_real_car_drives_while_the_page_holds_a_key(serve):
    with FakeCar(generate(TrackOptions(seed=1)), lidar_port=0, vesc_port=0) as real:
        (serve.folder / "hokuyo.toml").write_text(f'address = "{real.lidar.address}"\n')
        (serve.folder / "vesc.toml").write_text(f'port = "{real.vesc.address}"\n')
        page = serve(kind=lambda track, store, maps: Car(store))()
        setup = page.wait("setup")
        assert setup["deadman"]
        assert setup["real"] == ["LiDAR", "wheels"]
        frame = page.wait("frame", lambda frame: frame["wheels"]["ready"] and frame["state"])
        assert frame["control"]["held"]
        assert frame["wheels"]["battery"] == pytest.approx(11.8)
        assert 0.5 < frame["wheels"]["charge"] < 0.8
        assert page.ask("tune", slot="driver", values={"mode": "on"}) is None
        assert page.ask("hold", held=False) is None
        page.wait("frame", lambda frame: not frame["control"]["held"])

        def drives_itself(frame):
            page.drive(0.0, active=False, driver=True)
            return frame["control"]["source"] == "driver" and frame["wheels"]["speed"] > 0.5

        page.wait("frame", drives_itself)
        page.link.close()
        end = time.perf_counter() + 8
        while abs(real.state.speed) > 0.05:
            assert time.perf_counter() < end
            time.sleep(0.01)


def test_a_real_lidar_is_shown_with_what_it_sees(serve):
    hall = generate(TrackOptions(seed=1))
    with FakeCar(hall, lidar_port=0, vesc_port=0) as car:
        (serve.folder / "hokuyo.toml").write_text(f'address = "{car.lidar.address}"\n')
        page = serve(kind=Look)()
        assert page.wait("setup")["real"] == ["LiDAR"]
        seen = lambda frame: "lidar" in frame["layers"] and frame["lidar"]["seen"]  # noqa: E731
        frame = page.wait("frame", seen)
        assert frame["lidar"]["ready"]
        assert frame["lidar"]["seen"]["hits"] == 1
        assert 0.3 < frame["lidar"]["seen"]["left"] < 3
        assert frame["layers"]["lidar"][0]["points"].size > 1000
        assert frame["wheels"] is None
        car.lidar.plugged = False
        frame = page.wait("frame", lambda frame: not frame["lidar"]["ready"])
        assert frame["lidar"]["problem"]
        assert frame["lidar"]["seen"] is None


def test_driving_tuning_and_switching_from_the_page(serve):
    page = serve()()
    page.drive_until(lambda state: state and state["speed"] > 0.8)
    assert page.ask("tune", slot="control", values={"forward_speed": 1.5}) is None
    assert page.ask("switch", slot="physics", entry="kinematic") is None
    page.drive_until(lambda state: abs(state["speed"] - 1.5) < 0.1)
    page.wait("status", lambda status: status["slots"]["physics"]["entry"] == "kinematic")
    assert "less than or equal to 20" in page.ask(
        "tune", slot="control", values={"forward_speed": 1000}
    )
    assert "no module called" in page.ask("tune", slot="wings", values={})
    assert "unknown action" in page.ask("format_disk")
    assert page.ask("save", slot="control", preset="slow") is None
    status = page.wait("status", lambda status: status["slots"]["control"]["presets"])
    assert status["slots"]["control"]["values"]["forward_speed"] == 1.5


def test_what_an_assist_draws_moves_with_the_car(serve):
    page = serve()()
    page.wait("track")
    assert page.ask("tune", slot="brake_assist", values={"mode": "show"}) is None
    page.drive_until(lambda state: state["speed"] > 1.0)
    frame = page.wait("frame", lambda frame: frame["layers"].get("brake_assist"))
    points = frame["layers"]["brake_assist"][0]["points"].reshape(-1, 2)
    x, y, _ = frame["state"]["pose"]
    assert np.hypot(points[:, 0] - x, points[:, 1] - y).min() == pytest.approx(0.465, abs=0.02)

    page.ask("tune", slot="brake_assist", values={"margin": 1.0, "reaction": 1.0, "braking": 10})
    page.drive_until(lambda state: state["speed"] > 1.0)
    frame = page.wait("frame", lambda frame: frame["doing"])
    assert frame["doing"]["brake_assist"] in ("braking", "limiting speed")


def test_the_page_is_told_why_an_assist_cannot_help(serve):
    visit = serve()
    page, track = visit(), visit.sim.track
    assert page.wait("frame")["unable"] == {}
    visit.sim.use_track(dataclasses.replace(track, centerline=None))
    page.ask("switch", slot="steer_assist", entry="line")
    page.ask("tune", slot="steer_assist", values={"mode": "on"})
    page.drive_until(lambda state: state["speed"] > 0.5)
    frame = page.wait("frame", lambda frame: frame["unable"])
    assert frame["unable"] == {"steer_assist": "this map has no line"}


def test_recording_from_the_page(serve, tmp_path):
    page = serve()()
    recorder = page.sim.recorder
    recorder.folder = tmp_path / "recordings"
    assert page.wait("setup")["families"]["recording"]["recording"]["params"]
    assert page.ask("mark") == "nothing is being recorded"
    assert "not kept" in page.ask("save_last")

    assert page.ask("record", name="from the page", note="a note") is None
    assert page.latest["reply"]["result"].endswith("from-the-page.mcap")
    assert "already" in page.ask("record")
    now = page.wait("status", lambda status: status["recording"]["bytes"] > 1000)["recording"]
    assert now["recording"]
    assert now["file"].endswith("from-the-page.mcap")
    assert page.ask("mark", text="here") is None
    assert page.ask("tune", slot="recording", values={"leave_out": "drawings"}) is None
    left = page.wait(
        "status", lambda status: "drawings" in status["recording"]["values"]["leave_out"]
    )
    groups = {group["name"]: group["on"] for group in left["recording"]["groups"]}
    assert groups == {
        "driving": True, "sensors": True, "lidar": True, "drawings": False, "repeating": True
    }  # fmt: skip
    assert page.ask("save", slot="recording", preset="small") is None
    page.wait("status", lambda status: status["recording"]["slot"]["presets"] == ["small"])
    assert page.ask("tune", slot="recording", values={"leave_out": ""}) is None
    assert page.ask("load", slot="recording", preset="small") is None
    assert recorder.params.leave_out == "drawings"
    assert page.ask("end_recording") is None
    with Recording(recorder.folder / page.latest["reply"]["result"]) as recording:
        assert (recording.info.name, recording.info.note) == ("from the page", "a note")
        assert recording.info.marks == 1
        assert recording.info.left_out == ["drawings"]


def test_only_who_is_in_control_can_record(serve):
    start = serve(Access(KEYS))
    page = start(KEYS.watch)
    assert "only allows watching" in page.ask("record")
    page = start(KEYS.control)
    assert "take control" in page.ask("record")


def test_the_car_stops_when_the_page_goes_away(serve):
    visit = serve()
    page = visit()
    page.drive_until(lambda state: state and state["speed"] > 1.0)
    page.link.close()
    other = visit()
    other.wait("frame", lambda frame: abs(frame["state"]["speed"]) < 0.01)


def test_one_page_is_in_control_at_a_time(serve):
    visit = serve()
    first, second = visit(), visit()
    first.wait("setup")
    second.wait("setup")
    assert second.ask("reset") == "take control first"
    assert second.ask("hold", held=True) is None  # but anyone may stop the car
    second.wait("frame", lambda frame: frame["control"]["held"])
    assert second.ask("hold", held=False) == "take control first"
    assert second.ask("take_control") is None
    assert second.ask("hold", held=False) is None
    assert first.ask("reset") == "take control first"
    first.drive(1.0)  # ignored
    for _ in range(20):
        assert second.wait("frame")["control"]["source"] == "none"


def test_stopping_does_not_wait_for_slower_work(serve, monkeypatch):
    visit = serve()
    page = visit()
    page.wait("setup")
    monkeypatch.setattr(visit.sim, "maps", None)
    slow = threading.Event()
    monkeypatch.setattr(visit.sim.runtime, "set_speed", lambda value: slow.wait(5))
    page.link.send(json.dumps({"type": "call", "id": 99, "do": "speed", "with": {"value": 1}}))
    began = time.perf_counter()
    assert page.ask("hold", held=True) is None
    assert time.perf_counter() - began < 2.0
    slow.set()


def test_a_shared_page_needs_a_key(serve):
    visit = serve(Access(KEYS))
    stranger = visit("guess")
    with pytest.raises(ConnectionClosed) as refused:
        stranger.wait("setup")
    assert refused.value.rcvd.code == 4401

    watcher = visit(KEYS.watch)
    assert watcher.wait("setup")["role"] == "watch"
    for action in ("take_control", "reset", "hold"):
        assert "only allows watching" in watcher.ask(action, held=True)

    driver = visit(KEYS.control)
    assert driver.wait("status")["driver"] is None
    assert driver.ask("reset") == "take control first"
    assert driver.ask("take_control") is None
    assert driver.ask("reset") is None


def test_the_next_key_waits_after_a_wrong_one(serve, monkeypatch):
    monkeypatch.setattr("pyssarv.web.serving._WRONG_KEY_S", 0.4)
    visit = serve(Access(KEYS))
    visit(KEYS.watch).wait("setup")
    began = time.perf_counter()
    guesses = [visit(f"guess {i}") for i in range(3)]  # all at once
    assert visit(KEYS.watch).wait("setup")["role"] == "watch"
    assert time.perf_counter() - began > 1.0
    for guess in guesses:
        with pytest.raises(ConnectionClosed):
            guess.wait("setup")


def test_other_websites_cannot_connect(serve):
    with pytest.raises(InvalidStatus):
        serve()(origin="http://evil.example")


def test_nonsense_does_not_break_the_link(serve):
    page = serve()()
    page.wait("setup")
    for text in ("[]", "{}", "no", '{"type":"drive"}', '{"type":"call"}', '{"type":"ping"}'):
        page.link.send(text)
    page.drive(float("nan"))
    page.link.send('{"type":"call","id":5,"do":"tune","with":{"slot":"car_specs","values":7}}')
    assert page.wait("reply", lambda reply: reply["id"] == 5)["error"]
    assert page.ask("reset") is None


def test_the_files_are_served_with_safe_headers(serve):
    port = serve().port
    with urllib.request.urlopen(f"http://localhost:{port}/") as page:
        assert b"<title>PySSARV</title>" in page.read()
        assert "default-src 'self'" in page.headers["content-security-policy"]
    with urllib.request.urlopen(f"http://localhost:{port}/main.js") as script:
        assert "javascript" in script.headers["content-type"]
    with pytest.raises(urllib.error.HTTPError):
        urllib.request.urlopen(f"http://localhost:{port}/../server.py")


def scripts_of(static, name):
    """A script, and all that it imports."""
    found, waiting = {}, [name]
    while waiting:
        name = waiting.pop()
        if name not in found:
            found[name] = (static / name).read_text(encoding="utf-8")
            waiting += re.findall(r'from "\./([^"]+)";', found[name])
    return found


@pytest.mark.parametrize("page", ["index.html", "runs.html"])
def test_the_scripts_only_use_elements_that_the_page_has(page):
    static = Path(server.__file__).parent / "static"
    text = (static / page).read_text(encoding="utf-8")
    ids = re.findall(r'\bid="([^"]+)"', text)
    assert len(ids) == len(set(ids))
    (first,) = re.findall(r'<script type="module" src="([^"]+)">', text)
    for name, script in scripts_of(static, first).items():
        used = re.findall(r'\$\("([^"]+)"\)', script)
        assert set(used) <= set(ids), name
    for panel in re.findall(r'(?:data-shows|aria-controls)="([^"]+)"', text):
        assert panel in ids


def test_the_scripts_import_what_other_scripts_export():
    scripts = {
        script.name: script.read_text(encoding="utf-8")
        for script in (Path(server.__file__).parent / "static").glob("*.js")
    }
    for name, text in scripts.items():
        for wanted, source in re.findall(r'^import \{([^}]+)\} from "\./([^"]+)";', text, re.M):
            exported = " ".join(re.findall(r"^export (.+)", scripts[source], re.M))
            missing = set(re.findall(r"\w+", wanted)) - set(re.findall(r"\w+", exported))
            assert not missing, f"{name} imports {missing} from {source}"


def test_visitors_can_connect_before_the_server_runs():
    with listen("127.0.0.1", 0) as listening:
        socket.create_connection(listening.getsockname(), timeout=2).close()


def test_a_port_in_use_is_noticed():
    with listen("127.0.0.1", 0) as first, pytest.raises(OSError):
        listen("127.0.0.1", first.getsockname()[1])
