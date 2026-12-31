"""Trying a moment of a recording again, with another driver or other settings."""

import json
import time

import numpy as np
import pytest

from driving import assisted, hall
from pyssarv.car.drive import Car
from pyssarv.car.hokuyo import Hokuyo
from pyssarv.car.vesc import Vesc
from pyssarv.driver.follow_gap import FollowGap
from pyssarv.maps import TrackOptions, generate
from pyssarv.messages import DriveCommand, ManualInput
from pyssarv.record.again import UNFINISHED, Other, try_again
from pyssarv.record.info import RecordError, RunInfo
from pyssarv.record.library import Library
from pyssarv.record.measure import _assist_moments, _differences, compare
from pyssarv.record.recording import Recording
from pyssarv.record.repeat import Repeat
from pyssarv.web import replay
from test_drive import car, pad, release, wait_for  # noqa: F401
from test_repeat import never
from test_runs import folder, recorded, run, visit  # noqa: F401
from test_web import KEYS, unpack

TRACK = generate(TrackOptions(length=25.0, seed=3))
TOPICS = ("command", "asked", "control", "true_state", "driver", "brake_assist")


@pytest.fixture(scope="module")
def drive(tmp_path_factory):
    """A run in which people do all kinds of things. It is 14 s long."""
    sim = assisted(TRACK, driver={"speed": 2.0}, steer_assist={}, brake_assist={})
    sim.recorder.folder = tmp_path_factory.mktemp("recordings")
    slots, runtime = sim.runtime.slots, sim.runtime
    path = sim.recorder.start("everything")
    runtime.advance(5.0)
    slots["driver"].tune(speed=2.4)
    for _ in range(10):  # from 5 to 6 s
        sim.drive("keyboard", ManualInput(throttle=0.8, steering=0.5, active=True))
        runtime.advance(0.1)
    runtime.advance(2.0)
    slots["driver"].switch("follow_gap")
    runtime.advance(1.5)
    sim.reset()  # at 9.5 s
    slots["brake_assist"].tune(strength=60)
    runtime.advance(1.5)
    sim.hold()  # at 11 s
    runtime.advance(0.5)
    sim.hold(False)
    runtime.advance(2.5)
    sim.recorder.stop()
    return path


@pytest.fixture(scope="module")
def crash(tmp_path_factory):
    """The driver of a program goes straight into the wall."""
    sim = assisted(hall(12.0), driver={"method": "follow_gap"})
    sim.recorder.folder = tmp_path_factory.mktemp("recordings")
    path = sim.recorder.start("crash")
    for _ in range(50):
        sim.command(DriveCommand(3.0, 0.0))
        sim.runtime.advance(0.1)
    sim.recorder.stop()
    assert sim.state.contacts
    return path


def read(path, *topics):
    with Recording(path) as recording:
        found = {name: {} for name in topics}
        for name, one in recording.all_values(topics):
            found[name][one.count] = one.value
        return found


def info_of(path):
    with Recording(path) as recording:
        return recording.info


def assert_same(path, new, topics=TOPICS):
    before, now = read(path, *topics), read(new, *topics)
    for topic in topics:
        assert now[topic]
        for count, value in now[topic].items():
            assert before[topic].get(count) == value, f"{topic} {count}"


def assert_repeats(path):
    with Recording(path) as recording:
        result = Repeat(recording).run()
    assert result.identical, str(result.first)
    assert not result.notes


@pytest.mark.parametrize("at", [0.0, 5.55, 10.0])
def test_without_a_change_it_all_happens_again(drive, tmp_path, at):
    tried = try_again(drive, at, folder=tmp_path)
    assert not tried.changes
    assert not tried.notes
    assert tried.since == pytest.approx(at, abs=0.11)
    assert_same(drive, tried.path)
    assert_repeats(tried.path)
    before, now = info_of(drive), info_of(tried.path)
    assert (now.origin, now.done, now.name) == (drive.name, True, "nothing changed")
    assert now.end == pytest.approx(before.end, abs=0.03)
    assert now.start == pytest.approx(before.start + tried.since)
    assert [one.name for one in tmp_path.iterdir()] == [tried.path.name]


def test_it_goes_on_after_the_recording_as_the_car_would_have(tmp_path):
    def record(seconds):
        sim = assisted(TRACK, driver={"speed": 2.0}, brake_assist={})
        sim.recorder.folder = tmp_path
        path = sim.recorder.start()
        sim.runtime.advance(seconds)
        sim.recorder.stop()
        return path

    short, long = record(4.0), record(12.0)
    tried = try_again(short, 3.0, seconds=8.0)
    assert tried.driven == pytest.approx(8.0, abs=0.03)
    assert_repeats(tried.path)
    before, now = read(long, "true_state"), read(tried.path, "true_state")
    assert max(now["true_state"]) > 1100
    for count, state in now["true_state"].items():
        assert before["true_state"][count].pose == pytest.approx(state.pose, abs=1e-6)


def test_another_setting_prevents_the_crash(crash, tmp_path):
    before = crash.read_bytes()
    tried = try_again(crash, 1.0, {"brake_assist": Other(params={"mode": "on"})}, folder=tmp_path)
    assert tried.changes == ["brake assist: mode off \u2192 on"]
    assert_repeats(tried.path)
    assert crash.read_bytes() == before
    with Recording(crash) as then, Recording(tried.path) as now:
        compared = compare(then, now)
        assert now.info.contacts == 0
        assert now.info.changes == tried.changes
        assert now.settings()["brake_assist"]["params"]["mode"] == "on"
    rows = {row.name: (row.before, row.now) for row in compared.rows}
    assert rows["Wall contacts"] == (1, 0)
    assert rows["Distance"][1] < rows["Distance"][0]
    assert rows["Brake assist helped"][0] == 0 < rows["Brake assist helped"][1]
    assert "Then, it touched a wall here" in [text for _, text in compared.moments]
    assert not compared.decides_only


def test_another_driver_takes_another_way(drive, tmp_path):
    """The recording changes the driver later, which must not undo what is tried."""
    others = {"driver": Other("disparity_extender", {"speed": 1.5})}
    tried = try_again(drive, 3.0, others, folder=tmp_path)
    assert tried.changes == ["driver: disparity extender, speed 1.5"]
    assert_repeats(tried.path)
    with Recording(tried.path) as now, Recording(drive) as then:
        assert now.info.driver == "disparity_extender"
        assert now.settings()["driver"]["params"]["mode"] == "on"  # as it was
        assert {one["slot"] for one in now.events()} == {"brake_assist"}
        times = {one.time for one in now.values("control") if one.value.source == "keyboard"}
        before = {one.time for one in then.values("control") if one.value.source == "keyboard"}
        assert times == before
        ((parted, text),) = [one for one in compare(then, now).moments if "cm" in one[1]]
        assert 0 < parted < 2
        assert text == "10 cm from where it was then"


def test_the_driver_drives_alone(drive, tmp_path):
    """What people did in the recording after that is left out: keys, Stop, Reset and tuning."""
    tried = try_again(drive, 5.35, alone=True, folder=tmp_path)
    assert tried.changes == ["nobody drives by hand"]
    assert_repeats(tried.path)
    with Recording(tried.path) as now:
        assert now.info.alone
        assert not now.events()
        control = [one.value for one in now.values("control")]
        assert {(one.source, one.held) for one in control} == {("driver", False)}
        states = [one.value for one in now.values("true_state")]
        assert min(one.speed for one in states[100:]) > 1.0
        way = np.array([one.pose[:2] for one in states])
        assert np.hypot(*np.diff(way, axis=0).T).max() < 0.1  # never put back


def test_a_driver_that_was_off_can_drive(crash, tmp_path):
    """It wrote nothing in the recording, and what it writes now is read all the same."""
    sim = assisted(TRACK)
    sim.recorder.folder = tmp_path
    path = sim.recorder.start()
    sim.runtime.advance(2.0)
    sim.recorder.stop()
    tried = try_again(path, 0.5, {"driver": Other(params={"mode": "on"})}, seconds=6.0)
    assert_repeats(tried.path)
    assert info_of(path).distance == 0
    assert info_of(tried.path).distance > 5
    alone = try_again(path, 0.5, alone=True)
    assert alone.changes == ["nobody drives by hand", "driver: mode off \u2192 on"]
    assert info_of(alone.path).distance > 0.5


def test_another_rate(drive, tmp_path):
    tried = try_again(drive, 2.0, {"driver": Other(params={"rate_hz": 10.0})}, folder=tmp_path)
    assert_repeats(tried.path)
    with Recording(tried.path) as now:
        times = np.concatenate([log["now"] for slot, log in now.steps() if slot == "driver"])
        assert np.diff(times) == pytest.approx(0.1)
        assert times[-1] == pytest.approx(now.info.end, abs=0.11)


def test_another_car(drive, tmp_path):
    """Physics can be replaced too, and the car goes on from where it was."""
    tried = try_again(drive, 2.0, {"physics": Other("kinematic")}, seconds=2.0, folder=tmp_path)
    assert tried.changes == ["physics: kinematic"]
    assert_repeats(tried.path)
    before, now = read(drive, "true_state")["true_state"], read(tried.path, "true_state")
    way = [(before[count].pose, state.pose) for count, state in now["true_state"].items()]
    assert way[0][0] == pytest.approx(way[0][1], abs=0.02)
    assert way[-1][0] != way[-1][1]


def test_scans_that_were_left_out_are_worked_out_again(tmp_path):
    sim = assisted(TRACK, driver={"speed": 2.0})
    sim.recorder.folder = tmp_path
    sim.recorder.tune(leave_out="lidar, drawings")
    path = sim.recorder.start()
    sim.runtime.advance(4.0)
    sim.recorder.stop()
    tried = try_again(path, 2.0)
    assert_same(path, tried.path)
    assert len(read(tried.path, "scan")["scan"]) > 50


def test_until_a_lap_is_finished(tmp_path):
    sim = assisted(TRACK, driver={"speed": 2.0})
    sim.recorder.folder = tmp_path
    path = sim.recorder.start()
    sim.runtime.advance(3.0)
    sim.recorder.stop()
    tried = try_again(path, 2.0, {"driver": Other(params={"speed": 3.0})}, laps=1)
    info = info_of(tried.path)
    assert info.laps == 1
    assert 5 < tried.driven < 13
    assert not tried.notes


def test_a_driver_that_failed_can_be_replaced(tmp_path, monkeypatch):
    drives = FollowGap.drive

    def fail(self, now):
        if now.now > 2.0:
            raise ValueError("lost")
        return drives(self, now)

    sim = assisted(TRACK, driver={"method": "follow_gap", "speed": 2.0})
    sim.recorder.folder = tmp_path
    path = sim.recorder.start()
    monkeypatch.setattr(FollowGap, "drive", fail)
    sim.runtime.advance(6.0)
    sim.recorder.stop()
    assert abs(sim.state.speed) < 0.1

    again = try_again(path, 1.0)
    (note,) = again.notes
    assert "driver stopped after an error" in note
    assert_same(path, again.path, ("true_state",))
    for at in (1.0, 4.0):  # before and after it failed
        other = try_again(path, at, {"driver": Other("follow_wall")})
        assert not other.notes
        assert_repeats(other.path)
        with Recording(other.path) as now:
            assert list(now.values("true_state"))[-1].value.speed > 1.0
    monkeypatch.setattr(FollowGap, "drive", drives)
    mended = try_again(path, 1.0)
    assert info_of(mended.path).distance > 8


@pytest.mark.parametrize(
    ("at", "others", "why"),
    [
        (99.0, {}, "within the recording, from 0 to 14.0"),
        (-1.0, {}, "within the recording"),
        (float("nan"), {}, "within the recording"),
        (1.0, {"wings": Other()}, "no module called 'wings'"),
        (1.0, {"driver": Other("bird")}, "no driver called 'bird'"),
        (1.0, {"driver": Other(params={"speed": 99.0})}, "driver: speed"),
        (1.0, {"driver": Other(params={"wings": 1})}, "unknown parameter"),
    ],
)
def test_what_cannot_be_tried_is_refused(drive, tmp_path, at, others, why):
    with pytest.raises(RecordError, match=why):
        try_again(drive, at, others, folder=tmp_path)
    assert not list(tmp_path.iterdir())


def test_a_disk_that_fails_leaves_nothing(drive, tmp_path, monkeypatch):
    def full(self, data):
        raise OSError("No space left on device")

    monkeypatch.setattr("pyssarv.record.mcap.Writer._put", full)
    with pytest.raises(RecordError, match="No space left"):
        try_again(drive, 1.0, folder=tmp_path)
    assert not list(tmp_path.iterdir())


# A real car


@pytest.fixture
def by_hand(car, tmp_path, monkeypatch):  # noqa: F811
    """A pretend car that a person drives, and then the driver. Nothing may open a device again."""
    car.recorder.folder = tmp_path
    car.runtime.slots["driver"].switch("follow_gap")
    car.runtime.slots["driver"].tune(mode="on")
    release(car)

    def hold(seconds, **what):
        end = car.runtime.now + seconds
        car.pad.hold(**what)
        wait_for(lambda: car.runtime.now > end)

    path = car.recorder.start("car")
    hold(2.5, by_hand=True, throttle=1.0, steering=0.2)
    hold(3.0, driver=True)
    car.pad.let_go()
    car.recorder.stop()
    for kind in (Vesc, Hokuyo):
        monkeypatch.setattr(kind, "__init__", never)
        monkeypatch.setattr(kind, "step", never)
    return path


def sources(path):
    return [one.source for one in read(path, "control")["control"].values()]


def test_a_real_car_decides_again_with_what_it_measured(by_hand):
    same = try_again(by_hand, 1.0)
    assert not same.notes
    assert_same(by_hand, same.path, ("command", "control", "driver", "odometry", "telemetry"))
    with Recording(same.path) as recording:
        result = Repeat(recording).run()
    assert result.identical
    then, now = read(by_hand, "scan")["scan"], read(same.path, "scan")["scan"]
    assert len(now) > 100
    assert all(np.array_equal(then[count].ranges, one.ranges) for count, one in now.items())

    # Another driver, while a person drives: nothing changes until the person lets it drive.
    other = {"driver": Other("disparity_extender", {"speed": 0.5})}
    tried = try_again(by_hand, 1.0, other)
    assert set(sources(tried.path)) == set(sources(same.path)) == {"car_gamepad", "driver"}
    with Recording(by_hand) as then, Recording(tried.path) as now:
        compared = compare(then, now)
        assert compared.decides_only
        assert compared.moments
        assert min(when for when, _ in compared.moments) > 1.0
        assert any(text.endswith("m/s less") for _, text in compared.moments)
        assert now.info.kind == "pretend car"

    # What the driver would have done from the start on.
    alone = try_again(by_hand, 1.0, other, alone=True, seconds=2.0)
    with Recording(alone.path) as recording:
        answers = [
            one.time for one in recording.values("driver") if one.time > recording.info.start
        ]
        since = answers[2]  # until then, control may still have what the other driver wanted
        control = [one.value for one in recording.values("control") if one.time > since]
        speeds = [one.value.speed for one in recording.values("command") if one.time > since]
    assert {(one.source, one.held) for one in control} == {("driver", False)}
    assert max(speeds) == pytest.approx(0.5)
    page = unpack(replay.open_run(str(alone.path)))
    assert page["decides_only"]
    assert page["before"]["file"] == by_hand.name
    assert page["before"]["state"]["x"][:50] == pytest.approx(page["state"]["x"][:50], abs=0.01)
    with Recording(alone.path) as recording:
        top = recording.settings()["vesc"]["params"]["top_speed"]
    assert page["fastest"] == [{"time": 0.0, "speed": top}]

    longer = try_again(by_hand, 4.0, other, seconds=60.0)
    assert longer.notes == [
        "it ends where the recording ends, since nothing was measured after that"
    ]
    with pytest.raises(RecordError, match="hokuyo uses something real"):
        try_again(by_hand, 1.0, {"hokuyo": Other(params={"max_range": 3.0})})


def test_a_real_car_needs_its_scans(car, tmp_path):  # noqa: F811
    car.recorder.folder = tmp_path
    car.recorder.tune(leave_out="lidar")
    path = car.recorder.start()
    end = car.runtime.now + 1.5
    wait_for(lambda: car.runtime.now > end)
    car.recorder.stop()
    with pytest.raises(RecordError, match="cannot be tried again"):
        try_again(path, 0.5)


def test_a_car_without_its_parts_says_so(pad, tmp_path):  # noqa: F811
    nowhere = "tcp://127.0.0.1:1"
    bare = Car(pretend=(nowhere, nowhere))
    bare.recorder.folder = tmp_path
    with bare.runtime:
        path = bare.recorder.start()
        end = bare.runtime.now + 1.5
        wait_for(lambda: bare.runtime.now > end)
        bare.recorder.stop()
    (note,) = try_again(path, 0.5, alone=True).notes
    assert note.startswith("nothing came from the LiDAR and the VESC after this moment")


def test_a_car_that_stood_still_can_be_tried(car, tmp_path):  # noqa: F811
    """It was held all the time, as if somebody carried it, and the driver would have driven."""
    car.recorder.folder = tmp_path
    path = car.recorder.start()
    end = car.runtime.now + 2.0
    wait_for(lambda: car.runtime.now > end)
    car.recorder.stop()
    assert set(sources(path)) == {"none"}
    tried = try_again(path, 0.5, {"driver": Other(params={"speed": 0.7})}, alone=True)
    # It takes a moment until the driver has its first answer.
    assert set(sources(tried.path)[5:]) == {"driver"}
    assert max(one.speed for one in read(tried.path, "command")["command"].values()) > 0.5


# The numbers


def table(times, **columns):
    return {"time": times} | {name: np.asarray(one) for name, one in columns.items()}


def test_the_largest_differences_are_found():
    times = np.arange(0.0, 10.0, 0.01)
    then = table(times, speed=np.full(1000, 2.0), steering=np.zeros(1000))
    steering, speed = np.zeros(1000), np.full(1000, 2.0)
    steering[300:310], steering[700] = np.radians(10), np.radians(-5)
    speed[500:600] = 1.0
    found = list(_differences(then, table(times, speed=speed, steering=steering)))
    assert [text for _, text in found] == [
        "Steers 10.0\u00b0 further to the left", "Steers 5.0\u00b0 further to the right",
        "Asks for 1.0 m/s less",
    ]  # fmt: skip
    assert [when for when, _ in found] == pytest.approx([3.0, 7.0, 5.0], abs=0.1)
    assert not list(_differences(then, then))


def test_an_assist_that_steps_in_is_told_once():
    times = np.arange(0.0, 4.0, 0.01)
    names = np.empty(400, dtype=object)
    names[:] = [()] * 400
    helping = names.copy()
    for one in (*range(100, 130), *range(135, 160), *range(300, 310)):
        helping[one] = ("brake_assist",)
    then, new = table(times, helping=names), table(times, helping=helping)
    assert list(_assist_moments(then, new)) == [
        (pytest.approx(1.0), "Brake assist steps in"), (pytest.approx(3.0), "Brake assist steps in")
    ]  # fmt: skip
    assert [text for _, text in _assist_moments(new, then)] == ["Brake assist does not step in"] * 2


# The page and the command


def first_of(page):
    runs = page.wait("runs")["runs"]
    return next(one["file"] for one in runs if one["name"] == "first")


def test_the_page_tries_a_run_again(visit, folder):  # noqa: F811
    page = visit()
    first = first_of(page)
    choices = page.get("choices", file=first)
    assert {"driver", "steer_assist", "physics", "lidar", "control"} <= set(choices["slots"])
    assert "follow_gap" in choices["slots"]["driver"]
    assert "speed" in choices["slots"]["driver"]["follow_gap"]["shared"]
    assert choices["start"]["driver"]["params"]["speed"] == 2.0
    assert [one["slot"] for one in choices["changes"]][:2] == ["driver", "driver"]
    others = {"driver": {"entry": "", "params": {"speed": 1.2}}}
    made = page.get("try_again", file=first, at=1.0, others=others, seconds=3)
    page.wait("runs", lambda one: any(it["file"] == made["file"] for it in one["runs"]))
    opened = page.get("open", file=made["file"])
    assert opened["info"]["changes"] == ["driver: speed 2 \u2192 1.2"]
    before = opened["before"]
    assert before["file"] == first
    assert before["state"]["time"][0] == pytest.approx(0, abs=0.02)
    assert before["state"]["time"][-1] == pytest.approx(3, abs=0.03)
    assert {"name": "Laps", "unit": "", "before": 0, "now": 0, "digits": 0} in before["rows"]
    assert "no module" in page.ask("try_again", file=first, at=1.0, others={"wings": {}})
    page.get("delete", file=first)
    assert "not here any more" in page.get("open", file=made["file"])["before"]["problem"]
    assert not list(folder.glob(f"*{UNFINISHED}"))


def test_a_cancelled_try_leaves_nothing(visit, folder):  # noqa: F811
    page = visit()
    first = first_of(page)
    count = len(list(folder.iterdir()))
    details = {"file": first, "at": 0.5, "others": {}, "seconds": 600}
    call = {"type": "call", "id": 88, "do": "try_again", "with": details}
    page.link.send(json.dumps(call))
    page.wait("progress", seconds=20)
    page.get("cancel_repeat")
    reply = page._replies.get(88) or page.wait("reply", lambda one: one["id"] == 88, 20)
    assert "cancelled" in reply["error"]
    end = time.monotonic() + 5
    while len(list(folder.iterdir())) != count:
        assert time.monotonic() < end
        time.sleep(0.05)


def test_the_saved_values_of_another_driver_are_offered(folder, tmp_path):  # noqa: F811
    (tmp_path / "cfg" / "driver").mkdir(parents=True)
    (tmp_path / "cfg" / "driver" / "follow_gap.toml").write_text("bubble = 0.42\n")
    file = str(next(one for one in Library(folder).runs() if one.info.name == "first").file)
    for config, value in ((str(tmp_path / "cfg"), 0.42), (None, FollowGap.Params().bubble)):
        entry = replay.read_choices(str(folder / file), config)["slots"]["driver"]["follow_gap"]
        (bubble,) = (one for one in entry["params"] if one["name"] == "bubble")
        assert bubble["value"] == value


def test_who_may_only_watch_tries_nothing(visit):  # noqa: F811
    from pyssarv.web.access import Access

    page = visit(KEYS.watch, Access(KEYS))
    file = page.wait("runs")["runs"][0]["file"]
    assert page.get("choices", file=file)["slots"]
    assert "only allows watching" in page.ask("try_again", file=file, at=0.0, others={})


def test_the_command_tries_a_run_again(run, folder):  # noqa: F811
    code, text = run(
        "try", "first", "--from", "2", "--switch", "driver=follow_gap", "--set",
        "driver.speed=1.5", "--set", "steer_assist.mode=off", "--for", "3",
    )  # fmt: skip
    assert code == 0, text
    assert "driver: follow gap, speed 1.5" in text
    assert "steer assist: mode on \u2192 off" in text
    assert "In the same 3.0 s" in text
    assert "Average speed, m/s" in text
    code, text = run("list")
    assert "tried again from 2.0 s of" in text
    for wrong in (("--set", "speed=3"), ("--switch", "driver"), ("--set", "driver.speed=fast")):
        code, text = run("try", "first", *wrong)
        assert code == 1
        assert text.startswith("error: ")
    assert "which one?" in run("try")[1]


def test_what_is_told_about_a_run_survives_the_file():
    info = RunInfo(
        origin="a.mcap", tried_from=1.5, changes=["driver: speed 2 \u2192 3"], alone=True
    )
    assert RunInfo.of(info.texts()) == info
