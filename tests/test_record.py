"""Recording: starting, stopping, what is left out, and what goes wrong."""

import dataclasses
import errno
import json
import shutil
from types import SimpleNamespace
from typing import ClassVar

import numpy as np
import pytest

from driving import assisted, hall
from pyssarv.car.gamepad import NOTHING, Pressed
from pyssarv.core import ConfigStore, Module, ModuleParams, rate
from pyssarv.maps import TrackOptions, generate
from pyssarv.messages import DriveCommand, ManualInput, Pose
from pyssarv.record.info import RecordError
from pyssarv.record.recorder import Recorder
from pyssarv.record.recording import Recording
from pyssarv.sim import Simulation
from test_drive import wait_for

TRACK = generate(TrackOptions(length=20.0, bends=0.0))


def make(folder, track=TRACK, **assists):
    sim = assisted(track, **assists)
    sim.recorder.folder = folder
    return sim


def drive(sim, seconds, speed=1.0, steering=0.0):
    for _ in range(round(seconds / 0.1)):
        sim.command(DriveCommand(speed, steering))
        sim.runtime.advance(0.1)


def counts(recording, topic):
    return [one.count for one in recording.values(topic)]


def test_every_value_and_every_step_is_recorded(tmp_path):
    sim = make(tmp_path, driver={}, steer_assist={})
    states = []
    path = sim.recorder.start("first", "with a note")
    for _ in range(40):
        sim.runtime.advance(0.1)
        states.append(sim.state)
    assert sim.recorder.stop() == path
    with Recording(path) as recording:
        for name, topic in sim.runtime.bus.topics().items():
            written = counts(recording, name)
            if name in ("draw_lidar", "draw_car"):  # drawn again when somebody looks
                assert not written
            elif topic.latest and name not in ("track", "placement", "hold"):
                assert written == list(range(written[0], topic.latest.count + 1)), name
        found = {one.value for one in recording.values("true_state")}
        assert set(states) <= found
        table = recording.table("true_state")
        assert table["speed"][-1] == states[-1].speed
        assert table["pose.x"][-1] == states[-1].pose.x
        assert table["laps"].dtype.kind == "i"
        steps = sum(len(log["now"]) for slot, log in recording.steps() if slot == "physics")
        assert steps == pytest.approx(400, abs=2)
        info = recording.info
        assert (info.name, info.note, info.kind) == ("first", "with a note", "simulator")
        assert (info.map, info.driver, info.done) == (TRACK.name, "follow_wall", True)
        assert info.end - info.start == pytest.approx(4.0, abs=0.05)
        assert info.distance > 3
        assert info.top_speed == pytest.approx(table["speed"].max())
        assert recording.settings()["driver"]["params"]["mode"] == "on"


def test_it_says_nothing_about_whose_computer_it_is(tmp_path):
    import getpass
    import platform

    path = make(tmp_path).recorder.start()
    text = path.read_bytes().decode(errors="ignore")
    assert platform.node().removesuffix(".local") not in text
    assert len(getpass.getuser()) < 4 or getpass.getuser() not in text


def test_nothing_happens_unless_it_is_asked_to(tmp_path):
    sim = make(tmp_path)
    drive(sim, 0.5)
    assert sim.recorder._stream is None
    assert not list(tmp_path.iterdir())
    assert sim.recorder.stop() is None
    with pytest.raises(RecordError, match="not kept"):
        sim.recorder.save_last()
    with pytest.raises(RecordError, match="nothing is being recorded"):
        sim.recorder.mark()
    sim.recorder.options.tune(keep_last=False)
    sim.recorder.options.update()
    sim.recorder.wake()
    drive(sim, 0.5)
    assert sim.recorder._stream is None  # so nothing is packed


def test_only_one_recording_at_a_time(tmp_path):
    sim = make(tmp_path)
    sim.recorder.start("one")
    with pytest.raises(RecordError, match="already"):
        sim.recorder.start("two")
    sim.recorder.stop()
    sim.recorder.start("one")
    sim.recorder.stop()
    assert len(list(tmp_path.iterdir())) == 2  # neither replaced the other


def test_the_last_minutes_can_be_saved_afterward(tmp_path):
    sim = make(tmp_path)
    sim.recorder.options.tune(keep_last_for=20.0)
    sim.recorder.options.update()
    sim.recorder.wake()
    drive(sim, 1.0)
    sim.recorder.mark("here it begins")
    drive(sim, 1.0)
    first = sim.recorder.save_last("short")
    drive(sim, 50.0)
    second = sim.recorder.save_last()
    sim.recorder.rest()
    with Recording(first) as recording:
        assert recording.info.end - recording.info.start == pytest.approx(2.0, abs=0.1)
        assert [one["text"] for one in recording.events() if one["kind"] == "mark"]
        assert recording.info.distance > 0.5
        assert recording.info.marks == 1
    with Recording(second) as recording:  # up to one segment more than asked for
        assert 20.0 <= recording.info.end - recording.info.start <= 30.5
        assert recording.info.end == pytest.approx(sim.runtime.now, abs=0.1)
        written = counts(recording, "true_state")
        assert written == list(range(written[0], written[-1] + 1))


def test_it_ends_by_itself(tmp_path):
    def ends(sim, **options):
        sim.recorder.options.tune(**{"stop_after": 0.0, "stop_after_laps": 0} | options)
        sim.recorder.options.update()
        path, start = sim.recorder.start(), sim.runtime.now
        while sim.recorder.recording and sim.runtime.now < start + 90:
            sim.runtime.advance(0.5)
        with Recording(path) as recording:
            assert recording.info.done
            return recording.info

    sim = make(tmp_path, driver={"speed": 3.0})
    info = ends(sim, stop_after=3.0)
    assert info.end - info.start == pytest.approx(3.0, abs=0.1)
    info = ends(sim, stop_after_laps=1)
    assert info.laps == 1
    assert 3 < info.end - info.start < 25

    sim = make(tmp_path, hall(6.0))
    sim.recorder.tune(stop_after_crash=True)
    path = sim.recorder.start()
    drive(sim, 9.0, speed=2.0)
    assert not sim.recorder.recording
    with Recording(path) as recording:
        assert recording.info.contacts == 1
        table = recording.table("true_state")
        touched = table["time"][np.argmax(table["contacts"] > 0)]
        assert recording.info.end - touched == pytest.approx(2.0, abs=0.1)


def test_what_is_left_out_is_missing_and_the_rest_is_there(tmp_path):
    sim = make(tmp_path, driver={}, brake_assist={})
    sim.recorder.tune(leave_out="drawings, steer_assist")
    path = sim.recorder.start()
    sim.runtime.advance(4.0)
    sim.recorder.stop()
    with Recording(path) as recording:
        assert recording.info.left_out == ["drawings", "steer_assist"]
        assert recording.info.unrepeatable == ""
        for name in ("scan", "true_state", "brake_assist", "track"):
            assert counts(recording, name), name
        for name in ("draw_driver", "draw_brake_assist", "steer_assist"):
            # Only at the start, where a repeat has to begin with something
            late = [one for one in recording.values(name) if one.time > recording.starts[0] + 0.3]
            assert not late, name
    assert path.stat().st_size > 0


def test_the_page_can_show_what_everything_takes(tmp_path):
    sim = make(tmp_path, driver={}, steer_assist={})
    sim.recorder.tune(leave_out="scan")
    sim.recorder.start()
    sim.runtime.advance(8.0)
    groups = {one["name"]: one for one in sim.recorder.groups()}
    assert set(groups) == {"driving", "sensors", "lidar", "drawings", "repeating"}
    scans = groups["lidar"]["topics"]
    assert [(one["name"], one["on"]) for one in scans] == [("scan", False)]
    assert 30_000 < groups["lidar"]["rate"] < 100_000  # known, although it is left out
    assert groups["drawings"]["rate"] > 1000
    assert groups["repeating"]["rate"] > 1000
    assert not {"track", "car_specs", "draw_lidar"} & {
        topic["name"] for group in groups.values() for topic in group["topics"]
    }
    status = sim.recorder.status()
    assert status["recording"]
    assert status["seconds"] == pytest.approx(8.0, abs=0.1)
    assert status["bytes"] > 10_000
    json.dumps([status, *groups.values()], allow_nan=False)


@pytest.mark.parametrize(
    ("left_out", "why"),
    [
        ("", ""),
        ("drawings scan", ""),  # both are worked out again
        ("repeating", "read and remembered"),
        ("driving", "left out"),
        ("keyboard", "'keyboard' is left out"),
    ],
)
def test_it_knows_what_a_repeat_needs(tmp_path, left_out, why):
    sim = make(tmp_path)
    sim.recorder.tune(leave_out=left_out)
    found = sim.recorder.why_not_repeatable()
    assert why in found
    assert bool(found) == bool(why)


def test_a_run_can_be_read_while_it_is_recorded(tmp_path):
    sim = make(tmp_path)
    path = sim.recorder.start("still going")
    drive(sim, 5.0)
    with Recording(path) as recording:
        assert not recording.info.done
        assert recording.info.name == "still going"
        so_far = recording.table("true_state")["time"][-1]
        assert sim.runtime.now - 1.5 < so_far <= recording.info.end < sim.runtime.now + 0.1
    drive(sim, 1.0)
    sim.recorder.stop()
    with Recording(path) as recording:
        assert recording.info.done


def test_the_end_of_the_program_ends_the_recording(tmp_path):
    sim = make(tmp_path)
    with sim.runtime:
        path = sim.recorder.start()
        counted = sim.runtime.read("true_state").count
        wait_for(lambda: sim.runtime.read("true_state").count > counted + 20)
    assert not sim.recorder.recording
    with Recording(path) as recording:
        assert recording.info.done
        assert counts(recording, "true_state")[-1] == sim.runtime.read("true_state").count


def test_a_full_disk_ends_the_recording_and_not_the_drive(tmp_path, monkeypatch):
    sim = make(tmp_path)
    sim.recorder.start()
    drive(sim, 2.0)
    monkeypatch.setattr(shutil, "disk_usage", lambda folder: SimpleNamespace(free=1e9))
    drive(sim, 2.0)
    assert not sim.recorder.recording
    assert "1.0 GB are free" in sim.recorder.problem
    with pytest.raises(RecordError, match="free"):
        sim.recorder.start()
    before = sim.runtime.read("true_state").count
    drive(sim, 1.0)
    assert sim.runtime.read("true_state").count > before + 90


def test_a_failed_write_ends_the_recording_and_not_the_drive(tmp_path):
    sim = make(tmp_path)
    path = sim.recorder.start()
    drive(sim, 2.0)

    def full(data):
        raise OSError(errno.ENOSPC, "No space left on device")

    sim.recorder._file.writer._put = full
    drive(sim, 2.0)
    assert not sim.recorder.recording
    assert "No space left" in sim.recorder.problem
    assert sim.state.speed > 0.5
    with Recording(path) as recording:  # up to there
        assert counts(recording, "true_state")
    sim.recorder.start()  # and the next one works
    assert sim.recorder.problem == ""


def test_a_folder_that_cannot_be_made_is_reported(tmp_path):
    (tmp_path / "taken").write_text("a file")
    sim = make(tmp_path / "taken" / "recordings")
    with pytest.raises(RecordError, match="cannot be written"):
        sim.recorder.start()


class Buttons(Module):
    outputs: ClassVar = {"car_gamepad": Pressed}

    class Params(ModuleParams):
        rate_hz: float = rate(100.0)

    pressed = NOTHING

    def step(self, inputs, now):
        return {"car_gamepad": self.pressed}


def test_the_buttons_of_the_cars_gamepad_record_and_mark(tmp_path):
    sim = Simulation(TRACK, recordings=tmp_path)
    pad = sim.runtime.add("car_gamepad", Buttons).current
    sim.recorder.tune(keep_last=False)
    sim.recorder.wake()

    def press(**button):
        pad.pressed = dataclasses.replace(NOTHING, **button)
        sim.runtime.advance(0.1)
        pad.pressed = NOTHING
        sim.runtime.advance(0.1)

    press()
    press(record=True)
    wait_for(lambda: sim.recorder.recording)
    press(mark=True)
    wait_for(lambda: sim.recorder._file.tally.marks == 1)
    press(stop=True)
    press(record=True)
    wait_for(lambda: not sim.recorder.recording)
    sim.recorder.rest()
    (path,) = tmp_path.iterdir()
    with Recording(path) as recording:
        assert recording.info.marks == 1


class Odd(Module):
    outputs: ClassVar = {"odd": object}

    def step(self, inputs, now):
        return {"odd": print}


def test_a_topic_that_cannot_be_stored_does_not_stop_the_rest(tmp_path):
    sim = Simulation(TRACK, recordings=tmp_path)
    sim.runtime.add("odd", Odd)
    path = sim.recorder.start()
    drive(sim, 2.0)
    problems = {topic["name"]: topic["problem"] for group in sim.recorder.groups()
                for topic in group["topics"]}  # fmt: skip
    assert "cannot be stored" in problems["odd"]
    sim.recorder.stop()
    with Recording(path) as recording:
        assert len(counts(recording, "true_state")) > 190


def test_options_are_kept(tmp_path):
    store = ConfigStore(tmp_path / "config")
    sim = Simulation(TRACK, store=store)
    sim.recorder.tune(leave_out="drawings", keep_last_for=60.0)
    sim.recorder.options.save()
    again = Simulation(TRACK, store=store).recorder.params
    assert (again.leave_out, again.keep_last_for, again.keep_last) == ("drawings", 60.0, True)


def test_another_file_is_refused(tmp_path):
    path = tmp_path / "other.mcap"
    with pytest.raises(RecordError, match="No such file"):
        Recording(path)
    path.write_bytes(b"something else")
    with pytest.raises(RecordError, match="not an MCAP file"):
        Recording(path)


def test_a_car_that_is_carried_is_not_a_lap_or_a_way(tmp_path):
    sim = make(tmp_path)
    path = sim.recorder.start()
    drive(sim, 1.0)
    before = sim.state.pose
    sim.place(Pose(*TRACK.start))
    drive(sim, 1.0)
    sim.recorder.stop()
    with Recording(path) as recording:
        assert recording.info.distance < 2.5
        assert recording.info.laps == 0
        assert before.x != sim.state.pose.x


def test_a_recorder_can_listen_to_any_runtime(tmp_path):
    sim = make(tmp_path)
    recorder = Recorder(sim.runtime, lambda: {"kind": "test"}, tmp_path / "own")
    sim.recorder.start()
    path = recorder.start("both")
    drive(sim, 2.0)
    recorder.stop()
    sim.recorder.stop()
    with Recording(path) as recording:
        assert recording.info.kind == "test"
    assert not sim.runtime._watchers.all


def test_the_list_names_who_drove_longest(tmp_path):
    sim = make(tmp_path)
    first = sim.recorder.start()  # nobody drives yet
    drive(sim, 1.0)
    sim.recorder.stop()
    sim.runtime.slots["driver"].switch("follow_gap")
    sim.runtime.slots["driver"].tune(mode="on")
    sim.runtime.advance(0.5)
    second = sim.recorder.start()
    sim.runtime.advance(2.0)
    sim.drive("keyboard", ManualInput(throttle=0.5, active=True))
    sim.runtime.advance(0.2)
    sim.recorder.stop()
    assert "program" not in first.name
    assert "follow_gap" in second.name
    with Recording(first) as one, Recording(second) as two:
        assert (one.info.driver, two.info.driver) == ("program", "follow_gap")
