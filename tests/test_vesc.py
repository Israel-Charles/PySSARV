import math
import os
import struct
import sys
import threading

import numpy as np
import pytest

from pyssarv.car.link import Link, LinkError, host_and_port
from pyssarv.car.vesc import Vesc, board, protocol, settings
from pyssarv.core import Inputs
from pyssarv.messages import DriveCommand

ERPM = Vesc.Params().erpm_per_mps
VALUES = struct.pack(
    ">B 2h 4i h i h 4i 2i B i B 3h 2i B",
    4, 312, 456, -1234, 567, 0, 0, -250, 9200, 118, 0, 0, 0, 0,
    -600, 700, 2, 0, 7, 0, 0, 0, 0, 0, 1,
)  # fmt: skip


# The bytes


def test_messages_look_as_a_vesc_expects_them():
    assert protocol.packet(protocol.ask(protocol.VALUES)) == bytes.fromhex("02 01 04 40 84 03")
    assert protocol.packet(protocol.ask(protocol.FIRMWARE)) == bytes.fromhex("02 01 00 00 00 03")
    assert protocol.rpm(-4600) == bytes.fromhex("08 ff ff ee 08")
    assert protocol.brake(5) == bytes.fromhex("07 00 00 13 88")
    assert protocol.servo(0.5) == bytes.fromhex("0c 01 f4")
    assert protocol.servo(7) == protocol.servo(1)
    assert protocol.packet(bytes(300))[:3] == bytes.fromhex("03 01 2c")
    for size in (0, 513):
        with pytest.raises(protocol.ProtocolError):
            protocol.packet(bytes(size))


@pytest.mark.parametrize("size", [1, 74, 255, 256, 512])
def test_messages_are_found_however_they_arrive(size):
    message = bytes(range(1, 256)) * 3
    sent = protocol.packet(message[:size])
    for piece in (1, 7, 64, len(sent)):
        packets, found = protocol.Packets(), []
        stream = b"\x02\x00junk" + sent + b"\xff" + sent
        for at in range(0, len(stream), piece):
            found += packets.feed(stream[at : at + piece])
        assert found == [message[:size]] * 2


def test_damaged_messages_are_left_out_and_the_next_one_is_found():
    good = protocol.packet(VALUES)
    for at in range(len(good)):
        damaged = bytearray(good)
        damaged[at] ^= 0x10
        found = protocol.Packets().feed(bytes(damaged) + good * 10)
        assert found and set(found) == {VALUES}


def test_random_bytes_are_never_taken_for_a_message():
    random, packets = np.random.default_rng(1), protocol.Packets()
    for _ in range(300):
        assert packets.feed(random.bytes(100)) == []
    assert len(packets._waiting) <= 520


def test_values_are_read_in_their_units():
    values = protocol.values(VALUES)
    assert (values.board_temperature, values.motor_temperature) == (31.2, 45.6)
    assert (values.motor_current, values.battery_current) == (-12.34, 5.67)
    assert (values.duty, values.erpm, values.battery_voltage) == (-0.25, 9200, 11.8)
    assert (values.steps, values.controller) == (-600, 7)
    assert protocol.fault_name(values.fault) == "under voltage"
    assert (values.timed_out, values.switched_off) == (True, False)
    assert (protocol.fault_name(0), protocol.fault_name(99)) == ("", "number 99")
    for wrong in (b"", VALUES[:-1], b"\x05" + VALUES[1:]):
        with pytest.raises(protocol.ProtocolError):
            protocol.values(wrong)


def test_the_firmware_and_the_imu_are_read():
    found = protocol.firmware(b"\x00\x06\x0560_MK6\x00" + bytes(15))
    assert str(found) == "VESC 60_MK6 with firmware 6.05"
    sent = b"\x41\x01\xf8" + struct.pack(">6f", 0.5, 0, 1, 0, 0, 90)
    assert protocol.imu(sent) == protocol.RawImu((0.5, 0, 1), (0, 0, 90))
    assert protocol.imu(b"\x41\x01\xf8" + bytes(24)) is None
    with pytest.raises(protocol.ProtocolError):
        protocol.imu(b"\x41\x00\x07" + bytes(24))


def test_settings_are_read_and_changed_in_every_layout():
    new = {
        protocol.MOTOR_SETTINGS: dict(
            cut_start=10.2, cut_end=9.0, slowest=500.0, allow_braking=1, ramp=25000.0
        ),
        protocol.APP_SETTINGS: dict(timeout=150, timeout_brake=5.0, servo_output=1, app=3),
    }
    for (block, signature), layout in settings._LAYOUTS.items():
        sent = struct.pack(">BI", block, signature) + bytes(range(256)) * 2
        got = settings.changed(sent, **new[block])
        assert settings.read(got) == pytest.approx(new[block])
        size = sum(struct.calcsize(kind) for _, kind in layout.values())
        assert len(got) == len(sent)
        assert sum(a != b for a, b in zip(sent, got, strict=True)) <= size
        with pytest.raises(protocol.ProtocolError, match="cut off"):
            settings.read(sent[:20])


def test_settings_with_an_unknown_layout_are_left_alone():
    unknown = struct.pack(">BI", protocol.APP_SETTINGS, 1) + bytes(300)
    assert settings.read(unknown) is None
    with pytest.raises(protocol.ProtocolError, match="not known"):
        settings.changed(unknown, timeout=150)
    with pytest.raises(protocol.ProtocolError):
        settings.read(b"\x11")


# The port


def port(device, vid=0x0483, pid=0x5740):
    return type("Port", (), {"device": device, "vid": vid, "pid": pid})()


def test_the_only_vesc_is_found_by_itself(monkeypatch):
    found = [port("COM1", None, None), port("COM3")]
    monkeypatch.setattr(board.serialx, "list_serial_ports", lambda: found)
    assert board.find() == "COM3"
    assert board.find("COM7") == "COM7"
    found.append(port("COM4"))
    with pytest.raises(LinkError, match="more than one could be the VESC: COM3, COM4"):
        board.find()
    found.clear()
    with pytest.raises(LinkError, match="no VESC") as error:
        board.find()
    assert error.value.reason == "missing"


def test_addresses_are_checked():
    assert host_and_port("tcp://10.0.0.2:80") == ("10.0.0.2", 80)
    for wrong in ("tcp://10.0.0.2", "tcp://:80", "tcp://a:b", "tcp://a:99999"):
        with pytest.raises(LinkError, match="not an address"):
            host_and_port(wrong)
    with pytest.raises(LinkError) as error:
        Link("tcp://127.0.0.1:1")
    assert error.value.reason in ("missing", "silent")


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no pretend serial ports")
def test_a_serial_port_is_opened_for_one_program_only():
    ours, theirs = os.openpty()
    name = os.ttyname(theirs)

    def answer():
        packets, answers = protocol.Packets(), {0: b"\x00\x06\x05test\x00", 4: VALUES}
        while data := os.read(ours, 4096):
            for message in packets.feed(data):
                if message[0] == 99:
                    return
                os.write(ours, protocol.packet(answers[message[0]]))

    vesc = threading.Thread(target=answer, daemon=True)
    vesc.start()
    connected = board.Board(name)
    try:
        assert connected.firmware.hardware == "test"
        assert connected.ask(protocol.VALUES) == {protocol.VALUES: VALUES}
        with pytest.raises(LinkError, match="another program is using"):
            board.Board(name)
    finally:
        connected.send(b"\x63")
        vesc.join(2)
        connected.close()
        os.close(ours)
        os.close(theirs)
    with pytest.raises(LinkError, match="there is no port"):
        Link("/dev/not_there")


# The module


class Pretend:
    """Stands in for the connection. The motor turns at once as it is told."""

    firmware = protocol.Firmware((6, 6), "test")
    can_brake = 1
    unsure = 0  # orders that may not have arrived yet

    def __init__(self):
        self.orders, self.erpm, self.closed, self.quiet = [], 0.0, False, False

    def settings(self):
        return {"allow_braking": self.can_brake}

    def ask(self, *what, orders=()):
        self.send(*orders)
        if self.quiet:
            return {}
        self.unsure = 0
        values = bytearray(VALUES)
        values[1 + 22 : 1 + 26] = struct.pack(">i", round(self.erpm))
        values[1 + 52] = 0  # no fault
        return {protocol.VALUES: bytes(values)}

    def send(self, *orders):
        self.unsure = len(orders)
        for one in orders:
            self.orders.append(one)
            if one[0] == protocol.RPM:
                self.erpm = struct.unpack(">i", one[1:])[0]
            elif one[0] == protocol.BRAKE:
                self.erpm = 0.0

    def close(self):
        """Like a real port, which drops what was sent just before."""
        del self.orders[len(self.orders) - self.unsure :]
        self.closed = True


@pytest.fixture
def vesc(monkeypatch):
    made = []
    monkeypatch.setattr("pyssarv.car.vesc.find", lambda port: port)
    monkeypatch.setattr(
        "pyssarv.car.vesc.Board", lambda address: made.append(Pretend()) or made[-1]
    )
    module = Vesc(Vesc.Params(top_speed=3.0))
    module.made = made
    return module


def told_to(*command):
    return Inputs.of(command=DriveCommand(*command) if command else None, car_specs=None)


def drive(vesc, seconds, *command, start=0.0):
    """Step for a while. Returns what the motor was told, in m/s, and None where it brakes."""
    told = []
    for i in range(round(seconds * 100)):
        vesc.step(told_to(*command), start + i / 100)
        if command:
            order = vesc.made[-1].orders[-2]
            braking = order[0] == protocol.BRAKE
            told.append(None if braking else struct.unpack(">i", order[1:])[0] / ERPM)
    return told


def test_nothing_is_sent_before_the_first_command(vesc):
    drive(vesc, 1.0)
    assert vesc.made[0].orders == []
    vesc.close()
    assert vesc.made[0].orders == []
    assert vesc.made[0].closed


def test_a_vesc_that_may_not_brake_is_not_driven(vesc, monkeypatch):
    monkeypatch.setattr(Pretend, "can_brake", 0)
    told = [vesc.step(told_to(1.0, 0.0), i / 100) for i in range(20)]
    vesc.close()
    assert vesc.made[0].orders == []
    assert told[-1]["telemetry"].battery_voltage == 11.8
    assert told[-1]["vesc"].problem == "Allow Braking is off, so it does not drive"


def test_the_speed_follows_within_the_limits_of_the_car(vesc):
    told = drive(vesc, 1.0, 9.0, 0.0)
    assert told[-1] == pytest.approx(3.0)  # its own top speed
    assert max(np.diff(told)) <= 5.0 * 0.01 + 1e-3
    assert told[0] == pytest.approx(0.2, abs=1e-3)  # never slower than the motor can
    told = drive(vesc, 1.0, 0.0, 0.0, start=1.0)
    assert told[-1] is None
    assert told[5] == pytest.approx(3.0 - 6 * 0.08, abs=0.01)


def test_a_car_that_rolls_is_taken_over_at_its_speed(vesc):
    drive(vesc, 0.1)
    for rolls, starts_at in ((2.0, 2.0), (5.0, 3.0)):
        vesc._speed, vesc.made[0].erpm = 0.0, rolls * ERPM
        vesc.step(told_to(), 0.2)
        assert drive(vesc, 0.02, 3.0, 0.0, start=0.2)[0] == pytest.approx(starts_at, abs=0.06)


def test_it_stands_still_before_it_changes_direction(vesc):
    drive(vesc, 1.0, 1.0, 0.0)
    told = drive(vesc, 1.0, -1.0, 0.0, start=1.0)
    turned = next(i for i, one in enumerate(told) if one is not None and one < 0)
    assert None in told[:turned]
    assert told[-1] == pytest.approx(-1.0)


def test_very_slow_means_stop(vesc):
    assert drive(vesc, 0.1, 0.09, 0.0)[-1] is None
    assert drive(vesc, 0.1, 0.15, 0.0, start=1.0)[-1] == pytest.approx(0.2, abs=1e-3)
    assert drive(vesc, 0.1, -0.15, 0.0, start=2.0)[-1] == pytest.approx(-0.2, abs=1e-3)


def test_an_old_command_stops_the_car(vesc):
    drive(vesc, 1.0, 2.0, 0.2)
    inputs = told_to(2.0, 0.2)
    inputs.age = lambda name: 0.3
    for i in range(100):
        out = vesc.step(inputs, 1.0 + i / 100)
    motor, servo = vesc.made[0].orders[-2:]
    assert motor == protocol.brake(5.0)
    assert servo == protocol.servo(0.5)
    assert out["telemetry"].speed == 0


def test_closing_brakes_then_lets_go(vesc):
    drive(vesc, 1.0, 2.0, 0.2)
    vesc.close()
    kinds = [one[0] for one in vesc.made[0].orders[-3:]]
    assert kinds == [protocol.BRAKE, protocol.SERVO, protocol.CURRENT]
    assert vesc.made[0].closed
    vesc.close()


def test_a_silent_vesc_is_given_up_and_tried_again(vesc):
    drive(vesc, 0.1)
    vesc.made[0].quiet = True
    told = [vesc.step(told_to(), 0.1 + i / 100) for i in range(100)]
    lost = next(one["vesc"] for one in told if one and not one["vesc"].ready)
    assert lost.problem == "the VESC does not answer any more"
    assert vesc.made[0].closed
    assert len(vesc.made) == 1
    drive(vesc, 1.0, start=1.2)
    assert len(vesc.made) == 2


def test_steering_goes_through_its_middle_and_stops_at_its_ends():
    p = Vesc.Params(servo_middle=0.45, servo_left=0.8, servo_right=0.15, angle_right=0.3)
    assert (p.servo(0.0), p.servo(0.25), p.servo(-0.3)) == pytest.approx((0.45, 0.8, 0.15))
    assert (p.servo(1.0), p.servo(-1.0)) == pytest.approx((0.8, 0.15))
    for angle in (-0.3, -0.1, 0.0, 0.05, 0.25):
        assert p.angle(p.servo(angle)) == pytest.approx(angle)


def test_the_imu_can_be_mounted_any_way():
    raw = protocol.RawImu((0.0, 0.5, 1.0), (0.0, 0.0, 90.0))
    flat = Vesc.Params().in_car(raw)
    assert (flat.yaw_rate, flat.up, flat.left) == pytest.approx(
        (math.pi / 2, 9.807, 4.903), abs=1e-3
    )
    turned = Vesc.Params(imu_forward="y", imu_up="-z").in_car(raw)
    assert (turned.yaw_rate, turned.up) == pytest.approx((-math.pi / 2, -9.807), abs=1e-3)
    assert turned.forward == pytest.approx(4.903, abs=1e-3)
    assert Vesc.Params(imu_forward="z", imu_up="-z").in_car(raw) is None
