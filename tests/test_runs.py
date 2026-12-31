"""The recordings: finding, naming and deleting them, and what the Runs page gets."""

import json
import math
import os
import threading
import time
from contextlib import ExitStack
from urllib.request import urlopen

import numpy as np
import pytest
from websockets.sync.client import connect

from driving import assisted, hall
from pyssarv.car_specs import CarSpecs
from pyssarv.cli import main
from pyssarv.maps import TrackOptions, generate
from pyssarv.messages import DriveCommand
from pyssarv.record.info import RecordError
from pyssarv.record.library import Library
from pyssarv.record.recording import Recording
from pyssarv.record.worker import Worker
from pyssarv.web import replay
from pyssarv.web.access import Access
from pyssarv.web.replay import PART_S, open_run, read_part, repeat_run
from pyssarv.web.runs import Runs
from pyssarv.web.serving import Door, listen, make_server
from test_drive import car, pad, release, wait_for  # noqa: F401
from test_web import KEYS, Visitor, unpack

TRACK = generate(TrackOptions(length=25.0, seed=3))


@pytest.fixture(scope="module")
def recorded(tmp_path_factory):
    """Two runs: one on a track with everything in it, and one that ends at a wall."""
    folder = tmp_path_factory.mktemp("recordings")
    sim = assisted(TRACK, driver={"speed": 2.0}, steer_assist={})
    sim.recorder.folder = folder
    sim.recorder.start("first", "a note")
    sim.runtime.advance(4.0)
    sim.recorder.mark("a bend")
    sim.runtime.slots["driver"].tune(speed=2.5)
    sim.runtime.advance(1.0)
    sim.runtime.slots["driver"].switch("follow_gap")
    sim.runtime.slots["driver"].tune(mode="on")
    sim.runtime.advance(4.0)
    first = sim.recorder.stop()
    sim = assisted(hall(6.0), brake_assist={"mode": "show"})
    sim.recorder.folder = folder
    second = sim.recorder.start()
    for _ in range(40):
        sim.command(DriveCommand(2.0, 0.0))
        sim.runtime.advance(0.1)
    sim.recorder.stop()
    return first, second


@pytest.fixture
def folder(recorded, tmp_path):
    """The same runs, to be changed."""
    for path in recorded:
        (tmp_path / path.name).write_bytes(path.read_bytes())
    return tmp_path


# The folder


def test_runs_are_found_with_what_is_known_about_them(folder):
    (folder / "broken.mcap").write_bytes(b"nothing")
    (folder / "notes.txt").write_text("not a run")
    runs = {run.file: run for run in Library(folder).runs()}
    assert len(runs) == 3
    assert "not an MCAP file" in runs["broken.mcap"].problem
    (first,) = (run for run in runs.values() if run.info.name == "first")
    assert first.info.note == "a note"
    assert first.info.end - first.info.start == pytest.approx(9.0, abs=0.05)
    assert first.size == (folder / first.file).stat().st_size
    assert not first.growing
    assert Library(folder / "missing").runs() == []


def test_a_run_gets_another_name_and_note(folder):
    library = Library(folder)
    file = library.runs()[0].file
    before = [(one.count, one.value) for one in values_of(folder / file)]
    library.describe(file, name=" better ", note="Two\nlines")
    library.describe(file, name="best")
    (run,) = (run for run in library.runs() if run.file == file)
    assert (run.info.name, run.info.note) == ("best", "Two\nlines")
    assert before == [(one.count, one.value) for one in values_of(folder / file)]
    assert library.find("best") == folder / file


def values_of(path):
    with Recording(path) as recording:
        return list(recording.values("true_state"))


def test_runs_are_found_by_name(folder):
    library = Library(folder)
    (first,) = (run.file for run in library.runs() if run.info.name == "first")
    for name in (first, first.removesuffix(".mcap"), "first", str(folder / first)):
        assert library.find(name) == folder / first
    with pytest.raises(RecordError, match="pyssarv runs list"):
        library.find("other")
    with pytest.raises(RecordError):
        library.find("")


def test_only_files_in_the_folder_can_be_reached(folder, tmp_path_factory):
    other = tmp_path_factory.mktemp("elsewhere") / "secret.mcap"
    other.write_bytes(b"x")
    library = Library(folder)
    for name in (str(other), f"../{other.parent.name}/{other.name}", "..", "", "notes.txt", "a\0"):
        with pytest.raises((RecordError, ValueError)):
            library.delete(name)
    assert other.exists()


def test_a_run_that_is_recorded_now_is_left_alone(tmp_path):
    sim = assisted(TRACK)
    sim.recorder.folder = tmp_path
    sim.runtime.advance(5.0)
    path = sim.recorder.start()
    sim.runtime.advance(3.0)
    library = Library(tmp_path)
    (run,) = library.runs()
    assert run.growing
    assert run.info.end - run.info.start == pytest.approx(3.0, abs=1.1)
    for change in (library.delete, lambda file: library.describe(file, name="x")):
        with pytest.raises(RecordError, match="still being recorded"):
            change(path.name)
    sim.runtime.advance(1.0)
    sim.recorder.stop()
    assert values_of(path)[-1].count == sim.runtime.read("true_state").count
    library.delete(path.name)
    assert not path.exists()


def test_a_run_is_left_alone_while_time_stands_still(tmp_path):
    sim = assisted(TRACK)
    sim.recorder.folder = tmp_path
    with sim.runtime:
        path = sim.recorder.start()
        wait_for(lambda: path.stat().st_size > 20_000)
        sim.runtime.set_speed(0.0)
        long_ago = time.time() - 60
        os.utime(path, (long_ago, long_ago))
        wait_for(lambda: path.stat().st_mtime > long_ago + 30)
        with pytest.raises(RecordError, match="still being recorded"):
            Library(tmp_path).delete(path.name)
        sim.recorder.stop()
    Library(tmp_path).delete(path.name)


def test_a_run_that_was_cut_off_can_be_named(tmp_path):
    sim = assisted(TRACK)
    sim.recorder.folder = tmp_path
    sim.runtime.slots["driver"].tune(mode="on")
    path = sim.recorder.start("cut")
    sim.runtime.advance(5.0)
    sim.runtime.advance(8.0)
    data = path.read_bytes()
    sim.recorder.stop()
    path.write_bytes(data[:-5000])
    os.utime(path, (time.time() - 60,) * 2)
    library = Library(tmp_path)
    (run,) = library.runs()
    assert not run.info.done
    assert not run.growing
    assert run.info.end - run.info.start > 11
    assert run.info.distance > 1.0  # what was known when it was cut off
    library.describe(path.name, name="cut off")
    assert library.runs()[0].info.name == "cut off"
    assert not library.runs()[0].info.done
    assert values_of(path)


# What the page plays


def test_a_run_is_opened_with_what_spans_all_of_it(recorded):
    run = unpack(open_run(str(recorded[0])))
    states = values_of(recorded[0])
    assert run["seconds"] == pytest.approx(9.0, abs=0.05)
    assert run["state"]["x"] == pytest.approx([one.value.pose.x for one in states], abs=1e-4)
    start = run["info"]["start"]
    assert run["state"]["time"] == pytest.approx([one.time - start for one in states], abs=1e-3)
    assert [(one["kind"], one["text"]) for one in run["events"]] == [
        ("mark", "a bend"),
        ("change", "driver: speed 2 \u2192 2.5"),
        ("change", "driver: follow gap"),
    ]
    assert [one["entry"] for one in run["drivers"]] == ["follow_wall", "follow_gap"]
    assert run["drivers"][1]["time"] == pytest.approx(5.0, abs=0.1)
    assert run["control"][-1]["source"] == "driver"
    assert run["settings"]["driver"]["params"]["speed"] == "2"
    assert run["cars"][0]["wheelbase"] == CarSpecs().wheelbase
    assert [one["name"] for one in run["tracks"]] == [TRACK.name]
    assert run["tracks"][0]["time"] <= 0
    assert {"driver", "steer_assist"} <= set(run["layers"])
    assert not {"car", "lidar"} & set(run["layers"])  # the page draws them
    assert run["colors"]["unit"] == "m"
    assert run["telemetry"] is None


def test_the_parts_hold_every_scan_from_where_it_was_made(recorded):
    with Recording(recorded[0]) as recording:
        start, seconds = recording.info.start, recording.info.end - recording.info.start
        scans = {round(one.time - start, 6): one.value for one in recording.values("scan")}
        states = {one.count: one.value for one in recording.values("true_state")}
        reads = {}
        for slot, log in recording.steps():
            if slot == "lidar":
                read = log["read"][:, log["inputs"].index("true_state")]
                reads |= dict(zip(np.round(log["now"] - start, 6), read, strict=True))
    found, number = {}, 0
    while number * PART_S < seconds:
        part = unpack(read_part(str(recorded[0]), number))
        times = [one["time"] for one in part["scans"]]
        assert times == sorted(times)
        if number:  # what was seen just before is there too
            assert times[0] <= number * PART_S < times[1]
            assert part["layers"]["driver"][0]["time"] <= number * PART_S
        found |= {round(one["time"], 6): one for one in part["scans"]}
        number += 1
    assert found.keys() == scans.keys()
    for time_, scan in found.items():
        assert np.array_equal(scan["ranges"] / 1000, scans[time_].ranges)
        assert scan["farthest"] == scans[time_].max_range
        if time_ in reads:
            assert scan["pose"] == pytest.approx(list(states[reads[time_]].pose))
    assert not unpack(read_part(str(recorded[0]), 1000))["scans"][1:]


def test_a_real_car_is_shown_where_its_odometry_leads(car, tmp_path):  # noqa: F811
    car.recorder.folder = tmp_path
    path = car.recorder.start()
    release(car)
    car.pad.hold(by_hand=True, throttle=1.0, steering=0.5)
    start = car.real_one.state.pose
    wait_for(lambda: math.dist(car.real_one.state.pose[:2], start[:2]) > 1.0)
    car.pad.let_go()
    wait_for(lambda: abs(car.real_one.state.speed) < 0.01)
    end = car.real_one.state.pose
    counted = car.runtime.read("true_state").count
    wait_for(lambda: car.runtime.read("true_state").count > counted + 10)
    car.recorder.stop()

    run = unpack(open_run(str(path)))
    assert run["from_odometry"]
    x, y = (run["state"][name] - run["state"][name][0] for name in "xy")
    driven = math.dist(end[:2], start[:2])
    assert math.hypot(x[-1], y[-1]) == pytest.approx(driven, rel=0.3)
    assert run["state"]["heading"][-1] > run["state"]["heading"][0] + 0.1
    assert max(run["telemetry"]["speed"]) == pytest.approx(run["info"]["top_speed"], rel=0.2)
    part = unpack(read_part(str(path), 0))
    assert part["scans"]
    assert all(scan["pose"] is None for scan in part["scans"])
    drawn = [one for layer in part["layers"].values() for one in layer]
    assert drawn
    assert all(one["from_car"] for one in drawn)


def test_a_circle_from_odometry():
    states = {f"pose.{name}": np.zeros(50) for name in ("x", "y")}
    states |= {"time": np.linspace(0.0, 10.0, 50), "pose.heading": np.zeros(50)}
    times = np.arange(0.0, 10.0, 0.01)
    turning = np.full(times.size, 2 * math.pi / 10)
    odometry = {"time": times, "speed": np.full(times.size, 1.0), "yaw_rate": turning}
    replay._follow_odometry(states, odometry)
    assert states["pose.y"].max() == pytest.approx(10 / math.pi, abs=0.01)
    assert (states["pose.x"][-1], states["pose.y"][-1]) == pytest.approx((0, 0), abs=0.05)
    assert states["pose.heading"][-1] == pytest.approx(2 * math.pi, abs=0.02)


def test_what_was_drawn_once_is_in_every_recording(car, tmp_path):  # noqa: F811
    car.recorder.folder = tmp_path
    drawn = car.runtime.read("draw_rings")
    end = car.runtime.now + 1.5
    wait_for(lambda: car.runtime.now > end)
    path = car.recorder.start()
    wait_for(lambda: car.runtime.now > end + 1)
    car.recorder.stop()
    assert car.runtime.read("draw_rings") is drawn
    (rings,) = unpack(open_run(str(path)))["few"]["rings"]
    assert rings["time"] < 0
    assert len(rings["shapes"]) == len(drawn.value.shapes)


def test_assists_and_contacts_are_told(recorded):
    run = unpack(open_run(str(recorded[1])))
    assert run["state"]["contacts"][-1] == 1
    assert any(one["doing"] for one in run["assists"]["brake_assist"])
    assert any(one["showing"] == ["brake_assist"] for one in run["control"])


# The other process


def fail(text):
    raise ValueError(text)


def wait(seconds):
    time.sleep(seconds)


def test_the_worker_works_answers_and_fails(recorded):
    worker, shares = Worker(), []
    try:
        assert worker.run(open_run, str(recorded[0])) == open_run(str(recorded[0]))
        result = worker.run(repeat_run, str(recorded[0]), progress=shares.append)
        assert result["identical"]
        assert result["values"] > 5000
        assert shares[-1] == 1.0
        with pytest.raises(RecordError, match="No such file"):
            worker.run(open_run, "missing.mcap")
        with pytest.raises(RecordError, match="ValueError: oh"):
            worker.run(fail, "oh")
        threading.Timer(0.3, worker.cancel).start()
        began = time.perf_counter()
        with pytest.raises(RecordError, match="cancelled"):
            worker.run(wait, 60.0)
        assert time.perf_counter() - began < 10
        assert worker.run(open_run, str(recorded[1]))  # a new process
    finally:
        worker.close()


# The link


@pytest.fixture
def visit(folder):
    """Opens the Runs page, without a car."""
    with ExitStack() as cleanup:
        started = {}

        def visit(key="", access=None):
            if not started:
                listening = cleanup.enter_context(listen("127.0.0.1", 0))
                runs = Runs(Library(folder), Door(access or Access()), "blue car")
                web = make_server(runs.app)
                thread = threading.Thread(
                    target=web.run, kwargs={"sockets": [listening]}, daemon=True
                )
                thread.start()

                def finish():
                    web.should_exit = True
                    thread.join(5)
                    runs.close()

                cleanup.callback(finish)
                started["port"] = listening.getsockname()[1]
            link = connect(
                f"ws://localhost:{started['port']}/runs-link",
                ping_interval=None, max_size=None, close_timeout=0.5,
            )  # fmt: skip
            return Reader(cleanup.enter_context(link), key)

        yield visit


class Reader(Visitor):
    """A Runs page without a browser."""

    def get(self, action, **details):
        """The answer to a call, which can be a message of its own."""
        problem = self.ask(action, **details)
        assert problem is None
        reply = self.latest["reply"]
        return unpack(self.link.recv(timeout=8)) if reply.get("follows") else reply["result"]


def test_the_page_lists_opens_and_changes_runs(visit, folder):
    page = visit()
    setup = page.wait("setup")
    assert (setup["role"], setup["driving"], setup["name"]) == ("control", False, "blue car")
    runs = page.wait("runs")["runs"]
    (first,) = (run["file"] for run in runs if run["name"] == "first")
    assert page.get("open", file=first)["info"]["name"] == "first"
    assert page.get("part", file=first, number=1)["number"] == 1
    assert page.get("describe", file=first, name="other") is None
    page.wait("runs", lambda message: any(run["name"] == "other" for run in message["runs"]))
    assert page.get("delete", file=first) is None
    left = page.wait("runs", lambda message: len(message["runs"]) == 1)["runs"]
    assert left[0]["file"] != first
    assert not (folder / first).exists()
    assert "there is no recording" in page.ask("open", file=first)
    assert "there is no recording" in page.ask("open", file="../../keys.toml")
    assert "TypeError" in page.ask("open")
    assert "unknown action" in page.ask("format_disk")


def test_without_a_car_the_first_page_is_the_runs_page(visit):
    port = visit().link.remote_address[1]
    with urlopen(f"http://localhost:{port}/", timeout=5) as reply:
        assert reply.url.endswith("/runs.html")
        assert b"runs.js" in reply.read()


def test_the_page_repeats_a_run_and_can_go_on_meanwhile(visit):
    page = visit()
    runs = page.wait("runs")["runs"]
    (first,) = (run["file"] for run in runs if run["name"] == "first")
    page.link.send(json.dumps({"type": "call", "id": 77, "do": "repeat", "with": {"file": first}}))
    assert page.get("part", file=first, number=0)["scans"]
    reply = page._replies.get(77) or page.wait("reply", lambda one: one["id"] == 77, 40)
    assert reply["result"]["identical"]
    assert page.latest["progress"]["share"] == 1.0


def test_who_may_only_watch_changes_nothing(visit, folder):
    page = visit(KEYS.watch, Access(KEYS))
    assert page.wait("setup")["role"] == "watch"
    file = page.wait("runs")["runs"][0]["file"]
    assert page.get("open", file=file)["seconds"] > 3
    for action in ("delete", "repeat", "try_again", "cancel_repeat"):
        assert "only allows watching" in page.ask(action, file=file)
    assert "only allows watching" in page.ask("describe", file=file, name="mine")
    assert len(list(folder.iterdir())) == 2


# Commands


@pytest.fixture
def run(tmp_path, capsys, folder):
    def run(*args):
        code = main(
            ["runs", "--config", str(tmp_path / "config"), "--recordings", str(folder), *args]
        )
        output = capsys.readouterr()
        return code, output.out + output.err

    return run


def test_runs_are_listed(run, folder):
    code, text = run("list")
    assert code == 0
    assert "first" in text
    assert "9.0 s" in text
    assert "follow_wall" in text or "follow_gap" in text
    assert "1 contact" in text
    assert "    a note" in text


def test_a_run_is_repeated(run):
    code, text = run("repeat", "first")
    assert code == 0
    assert "Identical: all" in text
    code, text = run("repeat", "nothing like it")
    assert code == 1
    assert text.startswith("error: ")
    code, text = run("repeat")
    assert code == 1
    assert "which one?" in text
