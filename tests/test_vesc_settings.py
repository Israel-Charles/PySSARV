"""Reading, saving and changing the settings stored in a VESC."""

import struct

import pytest

from pyssarv.car.fake import FakeCar, FakeVesc
from pyssarv.car.vesc import backup, board, console, protocol, settings
from pyssarv.cli import main
from pyssarv.core import ConfigError
from pyssarv.maps import TrackOptions, generate

MOTOR, APP = protocol.MOTOR_SETTINGS, protocol.APP_SETTINGS
NEW = {
    MOTOR: {"cut_start": 10.2, "cut_end": 9.0, "min_erpm": 500.0, "allow_braking": 1, "ramp": 4e4},
    APP: {"timeout": 150, "timeout_brake": 5.0, "servo_output": 1, "app": 3},
}
FIRMWARE = protocol.Firmware((6, 6), "test", "0a" * 12)


def block(kind, signature, fill=0):
    return struct.pack(">BI", kind, signature) + bytes([fill]) * 500


# The bytes


@pytest.mark.parametrize("kind, signature", settings._LAYOUTS)
def test_only_the_wanted_bytes_change_in_every_layout(kind, signature):
    old = block(kind, signature, fill=1)
    new = settings.changed(old, **NEW[kind])
    assert settings.read(new) == pytest.approx(NEW[kind])
    named, others = settings.differences(old, new)
    assert named.keys() <= NEW[kind].keys()
    assert others == 0
    with pytest.raises(protocol.ProtocolError, match="cut off"):
        settings.read(new[:20])


def test_what_the_vesc_measures_itself_is_left_out():
    old = block(MOTOR, 788332866)
    now = bytearray(old)
    now[1 + 279 : 1 + 303] = b"\x07" * 24
    assert settings.differences(old, bytes(now)) == ({}, 0)
    assert settings.restored(old, bytes(now)) == bytes(now)
    now[1 + 303] = now[1 + 278] = 7
    assert settings.differences(old, bytes(now)) == ({}, 2)
    assert settings.differences(settings.restored(old, bytes(now)), old) == ({}, 0)


def test_settings_of_another_firmware_are_left_alone():
    unknown, old, new = block(APP, 1), block(APP, 486554156), block(APP, 2099347128)
    assert not settings.known(unknown)
    for wrong in (
        lambda: settings.read(unknown),
        lambda: settings.changed(unknown, timeout=150),
        lambda: settings.restored(old, new),
        lambda: settings.differences(new, new[:-1]),
        lambda: settings.read(b"\x11"),
    ):
        with pytest.raises(protocol.ProtocolError):
            wrong()


def test_what_a_car_needs():
    good = {**NEW[MOTOR], **NEW[APP]}
    assert settings.for_a_car(good, 36800) == {}
    bad = {"timeout": 0, "timeout_brake": 0, "servo_output": 0, "app": 1, "allow_braking": 0}
    better = {"timeout": 150, "timeout_brake": 5, "servo_output": 1, "app": 3, "allow_braking": 1}
    assert settings.for_a_car(good | bad | {"ramp": 25000}, 36800) == better | {"ramp": 40000}
    assert settings.for_a_car({"ramp": -1}, 36800) == {}  # it has no limit
    assert settings.for_a_car({"ramp": 100000}, 400000) == {}  # more is not possible


def test_values_are_read_as_somebody_types_them():
    assert settings.parse(["timeout=150", "allow_braking=on", "app=none", "cut_end=9.5"]) == {
        "timeout": 150, "allow_braking": 1, "app": 0, "cut_end": 9.5,
    }  # fmt: skip
    for wrong, said in {
        "timeout": "is not like timeout=150",
        "speed=3": "There are: timeout, ",
        "timeout=x": "timeout: 'x' is not a number",
        "timeout=0": "has to be from 50 to 10000 ms",
        "timeout=nan": "has to be from 50",
        "app=usb": "app: has to be one of: none, ppm",
    }.items():
        with pytest.raises(ValueError, match=said):
            settings.parse([wrong])


# The files


def test_a_backup_is_read_as_it_was_written(tmp_path):
    blocks = {MOTOR: block(MOTOR, 788332866, 3), APP: block(APP, 2099347128, 4)}
    path = backup.save(tmp_path, FIRMWARE, blocks, "first")
    found = backup.load(path)
    assert (found.blocks, found.firmware, found.name) == (blocks, FIRMWARE, "first")
    assert found.same_as(blocks)
    assert not found.same_as({**blocks, APP: settings.changed(blocks[APP], timeout=7)})
    assert "# Timeout: " in path.read_text()
    with pytest.raises(ConfigError, match="already a backup called 'first'"):
        backup.save(tmp_path, FIRMWARE, blocks, "first")
    for wrong in ("../up", ".hidden", "a/b"):
        with pytest.raises(ConfigError, match="cannot be the name"):
            backup.save(tmp_path, FIRMWARE, blocks, wrong)


def test_a_damaged_backup_is_refused(tmp_path):
    blocks = {MOTOR: block(MOTOR, 788332866), APP: block(APP, 2099347128)}
    path = backup.save(tmp_path, FIRMWARE, blocks)
    text = path.read_text()
    path.write_text(text[::-1].replace("00", "01", 1)[::-1])
    with pytest.raises(ConfigError, match="damaged"):
        backup.load(path)
    for wrong in ("", "hardware = 3", text[:400], "[motor]\nbytes = 'zz'"):
        path.write_text(wrong)
        with pytest.raises(ConfigError, match="not a backup"):
            backup.load(path)
    assert backup.newest(tmp_path, FIRMWARE) is None
    with pytest.raises(ConfigError, match="there is no backup"):
        backup.load(tmp_path / "none.toml")


def test_the_last_backup_of_this_vesc_is_found(tmp_path):
    blocks = {MOTOR: block(MOTOR, 788332866), APP: block(APP, 2099347128)}
    other = protocol.Firmware((6, 6), "test", "0b" * 12)
    for name, firmware, day in (("a", FIRMWARE, 2), ("b", FIRMWARE, 1), ("c", other, 3)):
        path = backup.save(tmp_path, firmware, blocks, name)
        text = path.read_text()
        saved = backup.load(path).saved
        path.write_text(text.replace(saved.isoformat(" "), f"2026-01-0{day} 10:00:00")
                        .replace(saved.isoformat("T"), f"2026-01-0{day}T10:00:00"))  # fmt: skip
    assert backup.newest(tmp_path, FIRMWARE).name == "a"


# The commands


@pytest.fixture(scope="module")
def running():
    track = generate(TrackOptions(length=20.0, bends=0.0))
    with FakeCar(track, lidar_port=0, vesc_port=0) as car:
        yield car.vesc


@pytest.fixture
def vesc(running, monkeypatch):
    """A pretend VESC with settings that do not suit a car."""
    monkeypatch.setattr(console, "_GONE_S", 0.05)
    good = dict(running.settings)
    running.settings[MOTOR] = settings.changed(good[MOTOR], allow_braking=0)
    running.settings[APP] = settings.changed(good[APP], timeout=1000, timeout_brake=0)
    running._stored = dict(running.settings)
    running.received.clear()
    yield running
    running.settings, running._stored = good, dict(good)
    running.forgets, running.restarts = False, True


@pytest.fixture
def run(vesc, tmp_path, capsys, monkeypatch):
    def run(*args, answer=None):
        def asked(text):
            print(text)
            if answer is None:
                raise EOFError
            return answer

        monkeypatch.setattr("builtins.input", asked)
        config = ["--config", str(tmp_path), "--address", vesc.address]
        code = main(["vesc", *args, *config])
        output = capsys.readouterr()
        return code, output.out + output.err

    return run


def stored(vesc):
    return [number for number in vesc.received if number in (13, 16, protocol.RESTART)]


def test_showing_changes_nothing(vesc, run):
    code, text = run()
    assert code == 0
    rows = [line.split() for line in text.splitlines()]
    assert ["timeout", "1000", "ms", "150", "ms", "Timeout"] in rows
    assert ["allow_braking", "off", "on", "Allow", "Braking"] in rows
    assert ["app", "uart", "APP", "to", "Use"] in rows
    assert stored(vesc) == []


@pytest.mark.parametrize("answer", ["", "n", "no", None])
def test_nothing_is_stored_without_a_yes(vesc, run, tmp_path, answer):
    code, text = run("set", answer=answer)
    assert "timeout         1000 ms   150 ms" in text
    assert "Nothing was changed." in text
    assert code == 1
    assert stored(vesc) == []
    assert not (tmp_path / "vesc_backups").exists()


def test_what_a_car_needs_is_stored_and_can_be_undone(vesc, run, tmp_path):
    before = dict(vesc.settings)
    code, text = run("set", answer="y")
    assert "The VESC still has these settings after the restart." in text
    assert code == 0
    assert vesc.settings == {
        MOTOR: settings.changed(before[MOTOR], allow_braking=1),
        APP: settings.changed(before[APP], timeout=150, timeout_brake=5),
    }
    assert len(list((tmp_path / "vesc_backups").glob("*.toml"))) == 1
    assert run("set") == (0, "  Nothing to change.\n")
    text = run("compare")[1]
    assert "timeout         1000 ms   150 ms" in text
    code, text = run("restore", answer="yes")
    assert code == 0
    assert vesc.settings == before
    assert f"pyssarv vesc restore {backup_names(tmp_path)[-1]}" in text
    assert "Nothing differs." in run("compare", backup_names(tmp_path)[0])[1]


def backup_names(folder):
    return sorted(path.stem for path in (folder / "vesc_backups").glob("*.toml"))


def test_only_the_block_that_changes_is_sent(vesc, run):
    assert run("set", "timeout=200", answer="y")[0] == 0
    assert stored(vesc) == [16, protocol.RESTART]
    assert settings.read(vesc.settings[APP])["timeout"] == 200
    assert settings.read(vesc.settings[MOTOR])["allow_braking"] == 0


def test_the_limits_of_a_battery(vesc, run):
    code, text = run("set", "--cells", "2")
    assert code == 1
    assert "the battery has 11.8 V, more than 2 cells can have (8.4 V)" in text
    assert "The battery has 11.8 V. 4 cells are empty at 12 V" in run("set", "--cells", "4")[1]
    vesc.settings[MOTOR] = settings.changed(vesc.settings[MOTOR], cut_start=20, cut_end=18)
    assert run("set", "--cells", "3", answer="y")[0] == 0
    found = settings.read(vesc.settings[MOTOR])
    assert (found["cut_start"], found["cut_end"]) == (10.2, 9.0)
    assert "cut_start has to be higher" in run("set", "cut_end=11")[1]


def test_a_vesc_that_forgets_is_noticed(vesc, run):
    vesc.forgets = True
    code, text = run("set", answer="y")
    assert code == 1
    assert "PROBLEM: the VESC did not keep all of it" in text
    assert "timeout         150 ms   1000 ms" in text


def test_a_vesc_that_does_not_restart_is_noticed(vesc, run, monkeypatch, tmp_path):
    monkeypatch.setattr(board, "_RESTARTS_S", 0.3)
    monkeypatch.setattr(board, "_ASK_AGAIN_S", 0.1)
    vesc.restarts = False
    code, text = run("set", answer="y")
    assert code == 1
    assert "the VESC took the settings, but it does not restart" in text
    assert f"pyssarv vesc compare {backup_names(tmp_path)[0]}" in text
    assert "still has" not in text
    assert vesc.received[protocol.RESTART] >= 2


def test_a_vesc_that_takes_another_value_is_noticed(vesc, run, monkeypatch):
    store = FakeVesc._store

    def limited(self, one):
        return store(self, settings.changed(one, ramp=30000) if one[0] == MOTOR else one)

    monkeypatch.setattr(FakeVesc, "_store", limited)
    code, text = run("set", "ramp=60000", answer="y")
    assert code == 1
    assert "PROBLEM: the VESC took other values" in text
    assert "ramp      60000 ERPM/s   30000 ERPM/s" in text


def test_nothing_is_stored_while_the_motor_turns(vesc, run, monkeypatch):
    turning = protocol.Values(25, 25, 0, 0, 0.2, 5000, 11.8, 0, 0, 0, False, False)
    monkeypatch.setattr(console.Console, "_values", lambda self: turning)
    code, text = run("set", answer="y")
    assert code == 1
    assert "the motor turns, so nothing was stored" in text
    assert stored(vesc) == []


def test_a_backup_of_another_firmware_or_vesc(vesc, run, tmp_path):
    folder = tmp_path / "vesc_backups"
    old = protocol.Firmware((6, 2), "test", "00" * 12)
    backup.save(folder, old, {MOTOR: block(MOTOR, 776184161), APP: block(APP, 486554156)}, "old")
    for action in ("compare", "restore"):
        code, text = run(action, "old", answer="y")
        assert code == 1
        assert "the backup old is of firmware 6.02, and the VESC has 6.06" in text
    other = protocol.Firmware((6, 6), "test", "0b" * 12)
    backup.save(folder, other, {**vesc.settings, APP: settings.changed(vesc.settings[APP],
                timeout=300)}, "other")  # fmt: skip
    code, text = run("restore", "other", answer="y")
    assert "It is of another VESC" in text
    assert code == 0
    assert settings.read(vesc.settings[APP])["timeout"] == 300


def test_an_unknown_firmware_is_left_to_vesc_tool(vesc, run):
    vesc.settings[MOTOR] = block(MOTOR, 5)
    for action in ("show", "backup", "set"):
        code, text = run(action, answer="y")
        assert code == 1
        assert "only VESC Tool can change them" in text
    assert stored(vesc) == []


def test_mistakes_get_one_clear_answer(run, tmp_path):
    assert "no backup of this VESC in" in run("restore")[1]
    assert "there is no backup" in run("compare", "none")[1]
    assert "timeout: has to be from 50" in run("set", "timeout=5")[1]
    assert "--cells is for pyssarv vesc set, from 2 to 24" in run("show", "--cells", "3")[1]
    assert "--cells is for" in run("set", "--cells", "1")[1]
    assert "pyssarv vesc backup does not take a b" in run("backup", "a", "b")[1]
    assert "pyssarv vesc show does not take timeout=1" in run("show", "timeout=1")[1]
    assert run("backup", "mine.v1")[0] == 0
    assert (tmp_path / "vesc_backups" / "mine.v1.toml").exists()
    for name in ("mine.v1", str(tmp_path / "vesc_backups" / "mine.v1.toml")):
        assert "Nothing differs." in run("compare", name)[1]


def test_a_folder_that_cannot_be_written(vesc, run, tmp_path):
    (tmp_path / "vesc_backups").write_text("not a folder")
    code, text = run("set", answer="y")
    assert code == 1
    assert "cannot be written" in text
    assert stored(vesc) == []


def test_a_vesc_that_is_not_there(tmp_path, capsys):
    config = ["--config", str(tmp_path), "--address", "tcp://127.0.0.1:1"]
    assert main(["vesc", *config]) == 1
    assert "error: " in capsys.readouterr().err
