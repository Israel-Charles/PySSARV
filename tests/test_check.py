import dataclasses
import re
import time
from pathlib import Path

import numpy as np
import pytest

from pyssarv.car import check, fake
from pyssarv.car.check import computer, lidar, network, vesc
from pyssarv.car.check.network import Network
from pyssarv.car.gamepad import STANDARD
from pyssarv.car.hokuyo.scip import Shape
from pyssarv.car.vesc import protocol, settings
from pyssarv.cli import main
from pyssarv.maps import TrackOptions, generate
from pyssarv.messages import Scan

LIDAR = "192.168.0.10"
VALUES = protocol.Values(25, 25, 0, 0, 0, 0, 11.8, 0, 0, 0, False, False)


@pytest.fixture(scope="module")
def car():
    track = generate(TrackOptions(length=20.0, bends=0.0))
    with fake.FakeCar(track, lidar_port=0, vesc_port=0) as car:
        yield car


@pytest.fixture
def run(tmp_path, capsys):
    def run(*args):
        code = main(["check", "--config", str(tmp_path), *args])
        output = capsys.readouterr()
        return code, output.out + output.err

    return run


# The commands


def test_a_good_vesc(run, car):
    code, text = run("vesc", "--address", car.vesc.address, "--seconds", "0.2")
    assert "VESC PySSARV fake with firmware 6.06" in text
    assert "battery 11.8 V, about 68% of 3 cells" in text
    assert "IMU, with its z up" in text
    assert "it drives on for 150 ms, then brakes with 10 A" in text
    assert "distance +0.00 m" in text
    assert "No problems found." in text
    assert code == 0


def test_the_vesc_is_only_read(car, run):
    car.vesc.received.clear()
    run("vesc", "--address", car.vesc.address)
    assert set(car.vesc.received) == {0, 4, 14, 17, 65}


def test_a_vesc_with_a_fault(run, car):
    car.vesc.fault = 5
    code, text = run("vesc", "--address", car.vesc.address)
    car.vesc.fault = 0
    assert "PROBLEM  fault: motor controller too hot" in text
    assert "1 problem found." in text
    assert code == 1


@pytest.mark.parametrize(
    "block, wrong, said",
    [
        (17, {"timeout": 1000}, "pyssarv vesc set timeout=150\n"),
        (17, {"timeout": 0}, "it drives on for ever"),
        (17, {"timeout_brake": 0}, "then only lets the car roll"),
        (17, {"servo_output": 0}, "the servo output is off"),
        (17, {"app": 1}, "the servo pin is used as an input"),
        (14, {"allow_braking": 0}, "Allow Braking is off"),
        (14, {"ramp": 25000}, "the speed by only 5.4 m/s²"),
        (14, {"min_erpm": 1200}, "lets go of the motor below 1200 ERPM, 0.26 m/s"),
        (14, {"cut_end": 12.0}, "below 12 V the motor gets no current"),
    ],
)
def test_settings_that_do_not_suit_a_car(run, car, monkeypatch, block, wrong, said):
    other = settings.changed(car.vesc.settings[block], **wrong)
    monkeypatch.setitem(car.vesc.settings, block, other)
    code, text = run("vesc", "--address", car.vesc.address)
    assert said in text
    assert "1 problem found." in text
    assert code == 1


def test_settings_of_an_unknown_firmware(run, car, monkeypatch):
    monkeypatch.setitem(car.vesc.settings, 14, b"\x0e" + bytes(300))
    code, text = run("vesc", "--address", car.vesc.address)
    assert "note     not all of its settings can be read" in text
    assert "it drives on for 150 ms" in text
    assert code == 0


def test_a_motor_without_a_temperature_sensor():
    values = [dataclasses.replace(VALUES, motor_temperature=one) for one in (-76.0, 31.0)]
    assert [vesc._motor_temperature(one) for one in values] == [
        "without a temperature sensor", "31 °C",
    ]  # fmt: skip


def test_an_imu_mounted_another_way(run, car, tmp_path):
    (tmp_path / "vesc.toml").write_text('imu_up = "-y"\n')
    assert 'set imu_up = "z"' in run("vesc", "--address", car.vesc.address)[1]


def test_a_lidar(run, car):
    text = run("lidar", "--address", car.lidar.address, "--seconds", "0.2")[1]
    assert "PySSARV fake UST-10LX" in text
    assert re.search(r"\d+ scans per second, 1081 beams each", text)
    assert "ahead " in text
    assert text.count("^") >= 1


@pytest.mark.parametrize(
    "every, said, expected",
    [
        (1, "ok       40 scans per second, 1081 beams each", 0),
        (2, "PROBLEM  20 scans per second, 1081 beams each, but ", 1),
    ],
)
def test_the_scans_of_a_lidar_are_counted(run, monkeypatch, every, said, expected):
    """Not with the pretend one, which is slower itself on a busy computer."""

    class Steady:
        shape = Shape(0, 1080, 540, 1440, 40.0)
        about, damaged = "steady", 0
        clock = (1 << 24) - 100  # it starts again at 0 meanwhile

        def __init__(self, address):
            pass

        def poll(self, wait):
            time.sleep(0.001)
            self.clock = (self.clock + 25 * every) % (1 << 24)
            return np.full(1081, 2000)

        def close(self):
            pass

    monkeypatch.setattr(lidar, "Scanner", Steady)
    monkeypatch.setattr(lidar, "_MEASURED_S", 0.1)
    code, text = run("lidar")
    assert said in text
    assert code == expected


def test_a_covered_lidar(run, car):
    car.lidar.covered = True
    code, text = run("lidar", "--address", car.lidar.address)
    car.lidar.covered = False
    assert "PROBLEM  covered: 100% of its beams end right at the LiDAR" in text
    assert code == 1


def test_options_that_do_not_fit(run):
    assert "of what" in run("--address", "COM3")[1]
    assert "pyssarv check computer" in run("lidar", "--fake", "10.0.0.2")[1]
    assert "is not an address" in run("lidar", "--address", "10.0.0.2:x")[1]


def test_the_computer_drives_a_pretend_car(run, monkeypatch):
    monkeypatch.setattr(computer, "_SETTLES_S", 1.0)
    monkeypatch.setattr(computer, "_DRIVES_S", 1.0)
    text = run("computer")[1]
    assert re.search(r"drove [\d.]+ m in 1 s", text)
    assert "cannot be reached" not in text


def test_the_computer_never_drives_what_may_be_a_real_motor(car, monkeypatch, capsys):
    monkeypatch.setattr(computer, "HARDWARE", "something else")
    monkeypatch.setattr(computer, "LIDAR_PORT", car.lidar.port)
    monkeypatch.setattr(computer, "VESC_PORT", car.vesc.port)
    car.vesc.received.clear()
    report = check.Report()
    computer.check(report, "127.0.0.1")
    assert "may be real, so it is left alone" in capsys.readouterr().out
    assert set(car.vesc.received) == {0}
    assert report.problems == 1


# The advice


def told(**about):
    what, todo = network.advice(Network(**{"system": "linux", "lidar": LIDAR} | about))
    return what, "\n".join(todo)


def test_the_network_port_has_no_address():
    what, todo = told(own="10.1.1.7", through="wlan0", wired={"eno1": True})
    assert "no address beside the LiDAR's" in what
    assert "ifname eno1" in todo
    assert "192.168.0.15/24" in todo
    todo = told(own="", wired={"eth0": True}, has_nmcli=False)[1]
    assert "sudo ip address add 192.168.0.15/24 dev eth0" in todo


def test_the_wireless_network_uses_the_same_addresses():
    what, todo = told(own="192.168.0.44", through="wlan0", wired={"eth0": True},
                      wireless=frozenset({"wlan0"}))  # fmt: skip
    assert "which is wireless" in what
    assert '192.168.0.15/32 ipv4.routes "192.168.0.10/32"' in todo


def test_nothing_is_plugged_in_or_the_lidar_is_silent():
    assert "no power" in told(wired={"eth0": False})[0]
    what, todo = told(own="192.168.0.15", through="eth0", wired={"eth0": True})
    assert "does not answer" in what
    assert "one program at a time" in todo


def test_other_systems_get_their_own_commands():
    assert "networksetup -setmanual" in told(system="darwin", own="10.0.0.2")[1]
    assert "ifconfig en6 alias 192.168.0.15 " in told(system="darwin", own="10.0.0.2")[1]
    assert "New-NetIPAddress" in told(system="win32")[1]
    assert network.look("127.0.0.1").own == "127.0.0.1"


def test_a_vesc_that_cannot_be_used_comes_with_what_to_do(tmp_path):
    def todo(reason, system="linux"):
        return "\n".join(vesc.todo(reason, system, tmp_path))

    assert "battery" in todo("missing")
    assert "Device Manager" in todo("missing", "win32")
    assert "99-pyssarv.rules" in todo("denied")
    assert "ModemManager" in todo("busy")
    assert "ModemManager" not in todo("busy", "win32")
    (tmp_path / "1-2").mkdir()
    (tmp_path / "1-2/idVendor").write_text("0483\n")
    (tmp_path / "1-2/idProduct").write_text("5740\n")
    assert "modprobe cdc_acm" in todo("missing")


def test_the_rules_are_where_the_advice_says():
    (copy, *_) = vesc.rules()
    file = Path(copy.removeprefix("sudo cp ").removesuffix(" /etc/udev/rules.d/"))
    text = file.read_text()
    assert 'ATTRS{idVendor}=="0483", ATTRS{idProduct}=="5740"' in text
    assert "ID_MM_DEVICE_IGNORE" in text
    assert all(line.count('"') % 2 == 0 for line in text.splitlines())


def test_a_gamepad_without_a_driver_comes_with_what_to_do():
    from pyssarv.car.check.gamepad import _no_driver

    assert "F710" in " ".join(_no_driver({(0x0483, 0x5740)}))
    told = " ".join(_no_driver({(0x2DC8, 0x3106)}))
    assert "2dc8:3106" in told
    assert "99-pyssarv.rules" in told


# The pictures


def test_the_picture_shows_the_room_from_above():
    angles = np.radians(np.arange(-135, 135.25, 0.25))
    ranges = np.full(angles.size, 30.0)
    ranges[np.abs(angles - np.pi / 2) < 0.1] = 2.0  # something on the left
    lines = lidar.picture(Scan(ranges, angles[0], np.radians(0.25), 30.0)).splitlines()
    row = next(line for line in lines if "^" in line)
    assert "#" in row[: row.index("^")]
    assert "#" not in row[row.index("^") :]


def test_the_gamepad_line_names_what_is_held():
    from pyssarv.car.check.gamepad import shown

    pressed = STANDARD.read({}, {0x136}, {})
    text = shown(pressed, {0x136})
    assert "held: by hand (buttons 0x136)" in text
    assert "held: nothing" in shown(STANDARD.read({}, set(), {}), set())
