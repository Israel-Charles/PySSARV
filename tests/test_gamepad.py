import contextlib
import os
import struct
import sys
import time

import pytest

from pyssarv.car.gamepad import STANDARD, Axis, Layout, layout_for, layouts, linux
from pyssarv.car.link import LinkError

STICK, TRIGGER = Axis(-32768, 32767), Axis(0, 255)
XBOX = {*range(0x130, 0x132), 0x133, 0x134, *range(0x136, 0x138), *range(0x13A, 0x13F)}
UNNAMED = set(range(0x130, 0x13E))  # numbered in a row, by a kernel without a driver for it
AXES = {0, 1, 2, 3, 4, 5, 16, 17}


def test_every_layout_is_complete():
    found = layouts()
    assert len(found) >= 6
    for one in found:
        assert one.name and one.ids
        assert all(id == id.lower() and len(id) == 9 for id in one.ids)
    ids = [id for one in found for id in one.ids]
    assert len(ids) == len(set(ids))


@pytest.mark.parametrize(
    ("id", "buttons", "name"),
    [
        ("046d:c219", UNNAMED, "Logitech F710 with its switch on D"),
        ("046d:c21f", XBOX, "Logitech F710 with its switch on X"),
        ("045e:02fd", XBOX, "Xbox One on Bluetooth"),
        ("054c:09cc", UNNAMED, "PlayStation 4 without its driver"),
        ("054c:09cc", XBOX, "standard"),
        ("2dc8:0000", XBOX, "standard"),
    ],
)
def test_the_layout_fits_the_gamepad(id, buttons, name):
    assert layout_for(id, buttons, AXES).name == name


@pytest.mark.parametrize(
    ("axes", "read_from"),
    [
        ({0, 1, 2, 3, 4, 5, 16, 17}, {"forward": 5, "back": 2}),
        ({0, 1, 2, 5, 9, 10, 16, 17}, {"forward": 9, "back": 10}),  # an 8BitDo on Bluetooth
        ({0, 1, 2, 5, 16, 17}, {"throttle": 5}),  # one with triggers that are only buttons
        ({0, 1, 3, 4, 16, 17}, {"throttle": 4}),
    ],
)
def test_the_triggers_are_found_where_they_are(axes, read_from):
    layout = layout_for("2dc8:6101", UNNAMED, axes)
    assert layout.axes == {"steering": 0, **read_from}
    assert layout.buttons == STANDARD.buttons


def test_a_gamepad_that_nobody_knows_has_no_layout():
    assert layout_for("1234:5678", {0x130, 0x131}, AXES) is None
    assert layout_for("1234:5678", XBOX, {0, 1}) is None


def test_sticks_and_triggers_are_read():
    limits = {0: STICK, 2: TRIGGER, 5: TRIGGER}
    rest = STANDARD.read({0: 900, 2: 0, 5: 0}, set(), limits)
    assert (rest.steering, rest.throttle, rest.by_hand, rest.stop) == (0, 0, False, False)
    left = STANDARD.read({0: -32768, 2: 0, 5: 255}, {0x136, 0x131}, limits)
    assert (left.steering, left.throttle, left.by_hand, left.stop) == (1, 1, True, True)
    assert STANDARD.read({0: 32767, 2: 255, 5: 0}, {0x137}, limits).throttle == -1
    one_stick = Layout("test", {"steering": 0, "throttle": 5}, STANDARD.buttons)
    assert one_stick.read({0: 0, 5: 0}, set(), {0: TRIGGER, 5: TRIGGER}).throttle == 1


def bits(numbers):
    """As in /sys/class/input, the highest word first."""
    size, whole = 8 * struct.calcsize("@l"), sum(1 << n for n in numbers)
    words = []
    while whole:
        words.append(f"{whole & (1 << size) - 1:x}")
        whole >>= size
    return " ".join(reversed(words)) + "\n"


def test_gamepads_are_told_from_keyboards_and_mice(tmp_path):
    for event, name, id, buttons, axes in (
        ("event2", "Keyboard", ("046d", "0001"), range(1, 200), ()),
        ("event11", "Pad 2", ("045e", "02EA"), XBOX, AXES),
        ("event3", "Pad 1", ("046d", "c219"), UNNAMED, AXES),
        ("event4", "Pad 1 Motion Sensors", ("054c", "09cc"), (), AXES),
    ):
        folder = tmp_path / event / "device"
        (folder / "capabilities").mkdir(parents=True)
        (folder / "id").mkdir()
        (folder / "name").write_text(name + "\n")
        (folder / "id/vendor").write_text(id[0] + "\n")
        (folder / "id/product").write_text(id[1] + "\n")
        (folder / "capabilities/key").write_text(bits(buttons) if buttons else "0\n")
        (folder / "capabilities/abs").write_text(bits(axes) if axes else "0\n")
    (tmp_path / "event5").mkdir()
    first, second = linux.gamepads(tmp_path)
    assert (first.name, first.path, first.id) == ("Pad 1", "/dev/input/event3", "046d:c219")
    assert (second.name, second.id) == ("Pad 2", "045e:02ea")
    assert second.buttons == XBOX
    assert linux.gamepads(tmp_path / "nothing") == []


def test_events_change_what_is_held():
    pad = object.__new__(linux.Pad)
    pad.values, pad.held, looked = {}, {5}, []
    pad._look = lambda: looked.append(1)
    event = linux._EVENT.pack
    pad.take(event(0, 0, 1, 0x136, 1) + event(0, 0, 1, 5, 0) + event(0, 0, 3, 0, -7))
    assert (pad.held, pad.values, looked) == ({0x136}, {0: -7}, [])
    pad.take(event(0, 0, 0, 3, 0))
    assert looked == [1]


@pytest.mark.skipif(
    not os.access("/dev/uinput", os.W_OK), reason="needs Linux and permission to use /dev/uinput"
)
def test_a_pretend_gamepad_is_read_by_linux_itself():
    import fcntl

    name, file = f"PySSARV test {os.getpid()}", os.open("/dev/uinput", os.O_WRONLY)
    try:
        for kind, set_bit, codes in ((1, 0x40045565, XBOX), (3, 0x40045567, AXES)):
            fcntl.ioctl(file, 0x40045564, kind)
            for code in codes:
                fcntl.ioctl(file, set_bit, code)
        for code in AXES:
            limits = struct.pack("@Hxx6i", code, 0, 0, 255, 0, 0, 0)
            fcntl.ioctl(file, 0x401C5504, limits)
        setup = struct.pack("@4H80sI", 3, 0x046D, 0xC21F, 1, name.encode(), 0)
        fcntl.ioctl(file, 0x405C5503, setup)
        fcntl.ioctl(file, 0x5501)
        pad, end = None, time.monotonic() + 5
        while pad is None and time.monotonic() < end:
            time.sleep(0.05)
            with contextlib.suppress(LinkError):
                pad = next((linux.Pad(p) for p in linux.gamepads() if p.name == name), None)
        if pad is None:
            pytest.skip("this user may not read gamepads")
        for kind, code, value in ((1, 0x136, 1), (3, 0, 0), (3, 5, 255), (0, 0, 0)):
            os.write(file, struct.pack("@llHHi", 0, 0, kind, code, value))
        time.sleep(0.1)
        now = pad.poll()
        assert (now.steering, now.throttle, now.by_hand, now.driver) == (1, 1, True, False)
        again = linux.Pad(pad.found)
        assert again.poll() == now  # also when it is opened with something held
        again.close()
    finally:
        os.close(file)
    time.sleep(0.2)
    with pytest.raises(LinkError, match="is gone"):
        pad.poll()
    pad.close()


def test_other_systems_have_none():
    if sys.platform != "linux":
        assert linux.gamepads() == []
