"""Repeating: what was recorded comes out again, exactly."""

import json
import threading
import time
from typing import ClassVar

import pytest

from driving import assisted, hall, square
from pyssarv.assist.braking import BRAKING
from pyssarv.assist.recovery import RECOVERY
from pyssarv.assist.steering import STEERING
from pyssarv.car.hokuyo import Hokuyo
from pyssarv.car.vesc import Vesc
from pyssarv.core import Module
from pyssarv.driver import DRIVER
from pyssarv.maps import TrackOptions, generate
from pyssarv.messages import DriveCommand, ManualInput, Scan
from pyssarv.record import mcap
from pyssarv.record.info import METADATA, RecordError
from pyssarv.record.recording import Recording
from pyssarv.record.repeat import Repeat
from pyssarv.sim import PHYSICS
from test_drive import car, pad, release, wait_for  # noqa: F401

TRACK = generate(TrackOptions(length=25.0, seed=3))


def make(folder, track=TRACK, **assists):
    sim = assisted(track, **assists)
    sim.recorder.folder = folder
    return sim


def repeat(path, segment=0):
    with Recording(path) as recording:
        return Repeat(recording, segment).run()


def assert_identical(result, *played_back):
    assert result.identical, str(result.first)
    assert sorted(result.played_back) == sorted(played_back)
    assert not result.notes


def drive(sim, seconds, speed=1.0, steering=0.0):
    for _ in range(round(seconds / 0.1)):
        sim.command(DriveCommand(speed, steering))
        sim.runtime.advance(0.1)


def test_a_live_run_with_everything_in_it(tmp_path):
    """Threads, all assists, a person who takes over, and changes of all kinds."""
    sim = make(tmp_path, steer_assist={}, brake_assist={}, recovery={})
    slots = sim.runtime.slots

    def until(seconds):
        end = sim.runtime.now + seconds
        wait_for(lambda: sim.runtime.now >= end)

    with sim.runtime:
        sim.runtime.set_speed(4.0)
        slots["driver"].tune(mode="on")
        path = sim.recorder.start("everything")
        until(4)
        for _ in range(15):
            sim.drive("keyboard", ManualInput(throttle=0.8, steering=0.5, active=True))
            until(0.1)
        slots["driver"].switch("follow_gap")
        slots["driver"].tune(mode="on", speed=2.5)
        until(3)
        sim.reset()
        slots["lidar"].tune(noise=0.02, seed=7)
        until(3)
        slots["physics"].switch("kinematic")
        slots["brake_assist"].tune(strength=60)
        slots["car_specs"].tune(wheelbase=0.3)
        until(3)
        sim.hold()
        until(0.5)
        sim.hold(False)
        until(8)
    with Recording(path) as recording:
        count = len(recording.starts)
        assert count >= 2
        changes = {one["slot"] for one in recording.events() if one["kind"] == "change"}
        assert changes == {"driver", "lidar", "physics", "brake_assist", "car_specs"}
        assert recording.info.end - recording.info.start > 20
    result = repeat(path)
    assert_identical(result)
    assert result.values > 10_000
    for segment in range(1, count):
        assert_identical(repeat(path, segment))


@pytest.mark.parametrize("entry", DRIVER.names())
def test_each_driver(tmp_path, entry):
    sim = make(tmp_path, square())
    sim.runtime.slots["driver"].switch(entry)
    sim.runtime.slots["driver"].tune(mode="on")
    sim.runtime.advance(2.0)
    path = sim.recorder.start()  # in the middle, with something to remember
    sim.runtime.advance(4.0)
    sim.recorder.stop()
    with Recording(path) as recording:
        assert recording.info.driver == entry
    assert sim.state.speed > 0.3
    assert_identical(repeat(path))


@pytest.mark.parametrize("entry", PHYSICS.names())
def test_each_physics_model(tmp_path, entry):
    sim = make(tmp_path, hall())
    sim.runtime.slots["physics"].switch(entry)
    drive(sim, 1.0, 3.0, 0.1)
    path = sim.recorder.start()
    drive(sim, 2.0, 5.0, -0.1)
    sim.recorder.stop()
    assert_identical(repeat(path))


@pytest.mark.parametrize(
    ("slot", "entry"),
    [
        (slot, entry)
        for slot, family in (
            ("brake_assist", BRAKING), ("steer_assist", STEERING), ("recovery", RECOVERY),
        )
        for entry in family.names()
    ],
)  # fmt: skip
def test_each_assist(tmp_path, slot, entry):
    """Into the wall, so that each of them has something to do."""
    sim = make(tmp_path, TRACK if entry == "line" else hall(10.0))
    sim.runtime.slots[slot].switch(entry)
    sim.runtime.slots[slot].tune(mode="on")
    drive(sim, 1.5, 2.0)
    path = sim.recorder.start()
    drive(sim, 6.0, 2.0, 0.1)
    sim.recorder.stop()
    with Recording(path) as recording:
        assert any(one.value.acting for one in recording.values(slot))
    assert_identical(repeat(path))


def test_from_the_last_minutes(tmp_path):
    sim = make(tmp_path, driver={})
    sim.recorder.options.tune(keep_last_for=10.0)
    sim.recorder.wake()
    sim.runtime.advance(25.0)
    path = sim.recorder.save_last()
    sim.recorder.rest()
    with Recording(path) as recording:
        assert recording.starts[0] > 5
        assert recording.info.distance > 5
    assert_identical(repeat(path))


@pytest.mark.parametrize("left_out", ["drawings", "lidar", "scan, true_state, drawings", "sensors"])
def test_with_something_left_out(tmp_path, left_out):
    sim = make(tmp_path, driver={}, steer_assist={})
    sim.recorder.tune(leave_out=left_out)
    sim.runtime.advance(1.0)
    path = sim.recorder.start()
    sim.runtime.advance(12.0)
    sim.recorder.stop()
    for segment in (0, 1):
        assert_identical(repeat(path, segment))


def test_a_part_that_cannot_be_repeated_is_skipped(tmp_path):
    sim = make(tmp_path, driver={}, brake_assist={})
    path = sim.recorder.start()
    sim.runtime.advance(3.0)
    sim.recorder.tune(leave_out="repeating")
    sim.runtime.advance(3.0)
    sim.runtime.slots["driver"].tune(speed=2.5)
    sim.runtime.advance(1.0)
    sim.recorder.tune(leave_out="")
    sim.runtime.advance(3.0)
    sim.recorder.stop()
    with Recording(path) as recording:
        assert recording.info.unrepeatable == ""
        assert recording.info.left_out == ["repeating"]
        assert sum(len(log["now"]) for slot, log in recording.steps() if slot == "driver") < 260
    result = repeat(path)
    assert result.identical, str(result.first)
    assert not result.played_back
    assert result.driven == pytest.approx(6.0, abs=0.2)
    assert result.notes == [
        "a part was skipped, since what each module read and remembered was left out"
    ]


def test_a_run_that_could_not_be_repeated_says_so(tmp_path):
    sim = make(tmp_path, driver={})
    sim.recorder.tune(leave_out="repeating")
    path = sim.recorder.start()
    sim.runtime.advance(1.0)
    sim.recorder.stop()
    with pytest.raises(RecordError, match="cannot be repeated: what each module"):
        repeat(path)


def test_it_hits_the_same_wall_at_the_same_moment(tmp_path):
    sim = make(tmp_path, hall(8.0))
    path = sim.recorder.start()
    drive(sim, 5.0, 3.0, 0.05)
    sim.recorder.stop()
    with Recording(path) as recording:
        assert recording.info.contacts >= 1
    assert_identical(repeat(path))


def test_a_run_that_is_still_going_on(tmp_path):
    sim = make(tmp_path, driver={})
    path = sim.recorder.start()
    sim.runtime.advance(5.0)
    assert_identical(repeat(path))
    sim.recorder.stop()


def rewrite(path, change):
    """Change the settings in a recording, as if it had been driven with others."""
    old = path.with_suffix(".old")
    path.rename(old)
    with old.open("rb") as file:
        index = mcap.read_index(file)
        writer = mcap.Writer(path, "test")
        writer.add_metadata(METADATA, index.metadata[METADATA])
        for channel in index.channels.values():
            writer.add_channel(channel)
        for place in index.chunks:
            builder = mcap.ChunkBuilder()
            for one in mcap.read_chunk(file, place, index.channels):
                data = bytes(one.data)
                if one.channel.topic == "pyssarv/settings":
                    body = json.loads(data)
                    change(body["slots"])
                    data = json.dumps(body).encode()
                builder.add(one.channel.id, one.count, one.time, data)
            writer.add_chunk(builder.finish())
        writer.close()


def test_other_settings_give_the_first_difference(tmp_path):
    sim = make(tmp_path, driver={"speed": 2.0})
    path = sim.recorder.start()
    sim.runtime.advance(3.0)
    sim.recorder.stop()

    rewrite(path, lambda slots: None)
    assert_identical(repeat(path))
    rewrite(path, lambda slots: slots["driver"]["params"].update(speed=2.5))
    result = repeat(path)
    assert not result.identical
    assert result.first.slot == "driver"
    assert result.first.topic == "driver"
    assert "speed" in str(result.first)
    assert result.different < result.values


def test_what_is_gone_is_named(tmp_path):
    sim = make(tmp_path, driver={})
    path = sim.recorder.start()
    sim.runtime.advance(2.0)
    sim.recorder.stop()

    def change(slots):
        slots["driver"]["params"]["old_setting"] = 1.0
        slots["steer_assist"]["entry"] = "one_from_before"
        slots["lidar"]["params"]["beams"] = "many"

    rewrite(path, change)
    result = repeat(path)
    assert result.identical  # what is played back is what was recorded
    assert result.notes == ["driver has no setting 'old_setting' any more"]
    assert "one_from_before" in result.played_back["steer_assist"]
    assert "beams" in result.played_back["lidar"]


def test_only_modules_of_a_family_or_of_this_project_are_built(tmp_path):
    sim = make(tmp_path, driver={})
    path = sim.recorder.start()
    sim.runtime.advance(1.0)
    sim.recorder.stop()

    def change(slots):
        for setting in slots.values():
            setting.update({"family": "", "class": "subprocess:Popen"})

    rewrite(path, change)
    with pytest.raises(RecordError, match="nothing in it can be repeated"):
        repeat(path)


def test_a_file_cannot_make_a_repeat_open_a_device(tmp_path, monkeypatch):
    sim = make(tmp_path, driver={})
    path = sim.recorder.start()
    sim.runtime.advance(1.0)
    sim.recorder.stop()

    def change(slots):
        real = {"family": "", "class": "pyssarv.car.vesc:Vesc", "params": {}, "outside": False}
        slots["driver"].update(real)

    monkeypatch.setattr(Vesc, "__init__", never)
    rewrite(path, change)
    result = repeat(path)
    assert result.played_back == {"driver": "it uses something real"}


def never(*args, **kwargs):
    raise AssertionError("a repeat must not open a device")


def test_a_car_with_all_that_it_measured(car, tmp_path, monkeypatch):  # noqa: F811
    """A pretend one. What it measured is played back, and what it decided is worked out again."""
    car.recorder.folder = tmp_path
    path = car.recorder.start("car")
    slots = car.runtime.slots
    slots["driver"].tune(mode="on")
    slots["brake_assist"].tune(mode="on")
    seen = {}

    def note(topic):
        latest = car.runtime.read(topic)
        if latest:
            seen.setdefault(topic, {})[latest.count] = latest.value

    release(car)
    car.pad.hold(driver=True)
    start = car.runtime.now
    while car.runtime.now < start + 6:
        note("telemetry"), note("scan")
        time.sleep(0.002)
    wait_for(lambda: car.runtime.read("telemetry").value.speed > 0.3)
    slots["driver"].switch("follow_gap")
    slots["driver"].tune(mode="on")
    until = car.runtime.now + 6
    wait_for(lambda: car.runtime.now > until)
    car.pad.let_go()
    car.recorder.stop()
    with Recording(path) as recording:
        assert recording.info.kind == "pretend car"
        assert recording.info.distance > 1
        for topic in ("scan", "telemetry"):
            found = {one.count: one.value for one in recording.values(topic)}
            assert sorted(found) == list(range(min(found), max(found) + 1)), topic  # none missing
            assert len(seen[topic]) > 50
            for count, value in seen[topic].items():
                if isinstance(value, Scan):
                    assert (found[count].ranges == value.ranges).all()
                elif count >= min(found):
                    assert found[count] == value
        count = len(recording.starts)

    monkeypatch.setattr(Vesc, "connect", never)
    monkeypatch.setattr(Vesc, "__init__", never)
    monkeypatch.setattr(Hokuyo, "__init__", never)
    for segment in range(count):
        result = repeat(path, segment)
        assert_identical(result, "car_gamepad", "hokuyo", "vesc")
    assert result.values > 100


def test_a_car_is_repeated_where_its_scans_are_recorded(car, tmp_path):  # noqa: F811
    def drive_for(seconds):
        end = car.runtime.now + seconds
        wait_for(lambda: car.runtime.now > end)

    car.recorder.folder = tmp_path
    path = car.recorder.start()
    release(car)
    drive_for(1.5)
    car.recorder.tune(leave_out="scan")
    drive_for(1.5)
    car.recorder.tune(leave_out="")
    drive_for(1.5)
    car.recorder.stop()
    with Recording(path) as recording:
        assert (recording.info.left_out, recording.info.unrepeatable) == (["scan"], "")
    result = repeat(path)
    assert result.identical, str(result.first)
    assert "'scan' was not recorded all the time" in result.played_back["brake_assist"]


def test_a_car_without_its_scans_cannot_be_repeated(car, tmp_path):  # noqa: F811
    car.recorder.folder = tmp_path
    car.recorder.tune(leave_out="lidar")
    assert "'scan' is left out" in car.recorder.why_not_repeatable()
    path = car.recorder.start()
    end = car.runtime.now + 1
    wait_for(lambda: car.runtime.now > end)
    car.recorder.stop()
    with Recording(path) as recording:
        assert "'scan'" in recording.info.unrepeatable
    with pytest.raises(RecordError, match="cannot be repeated"):
        repeat(path)


class Counting(Module):
    """Remembers a number, and something that cannot be stored."""

    outputs: ClassVar = {"counted": float}

    def __init__(self, params=None):
        super().__init__(params)
        self.count, self.lock = 0, threading.Lock()

    def step(self, inputs, now):
        self.count += 1
        return {"counted": float(self.count)}


def test_a_module_from_elsewhere(tmp_path):
    sim = make(tmp_path)
    sim.runtime.add("counting", Counting)
    sim.runtime.advance(1.0)
    path = sim.recorder.start()
    sim.runtime.advance(2.0)
    sim.recorder.stop()
    result = repeat(path)
    assert result.identical
    assert "counting" in result.played_back  # code from elsewhere only runs if it is asked to
    with Recording(path, trusted={__name__}) as recording:
        assert next(recording.values("counted")).value > 1
        result = Repeat(recording, trusted={__name__}).run()
    assert result.identical, str(result.first)
    assert not result.played_back
    assert result.notes == ["counting starts without its lock"]
