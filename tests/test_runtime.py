import sys
import threading
import time
from typing import ClassVar

import numpy as np
import pytest

from pyssarv.core import Family, Module, ModuleParams, Runtime, Watcher, WiringError, param, rate
from pyssarv.core.timing import Schedule


class Counter(Module):
    outputs: ClassVar = {"count": int}

    class Params(ModuleParams):
        rate_hz: float = rate(100.0)
        by: int = param(1)

    def __init__(self, params=None):
        super().__init__(params)
        self.count = 0
        self.times = []

    def hand_over(self):
        return {"count": self.count}

    def take_over(self, state):
        self.count = state["count"]

    def step(self, inputs, now):
        self.times.append(now)
        self.count += self.params.by
        return {"count": self.count}


class Down(Counter):
    def step(self, inputs, now):
        self.count -= self.params.by
        return {"count": self.count}


class Crash(Counter):
    def step(self, inputs, now):
        raise RuntimeError("wheel fell off")


class Reader(Module):
    inputs: ClassVar = {"count": int}
    outputs: ClassVar = {"seen": tuple}

    def __init__(self, params=None):
        super().__init__(params)
        self.log = []

    def step(self, inputs, now):
        self.log.append((round(now, 3), inputs["count"], inputs.is_new("count")))
        return {"seen": tuple(self.log)}


COUNTERS = Family("counter", Counter)
COUNTERS.register("up")(Counter)
COUNTERS.register("down")(Down)
COUNTERS.register("crash")(Crash)


@pytest.fixture
def runtime():
    runtime = Runtime()
    runtime.add("counter", COUNTERS, "up")
    runtime.add("reader", Reader)
    return runtime


def status(runtime, name):
    return next(s for s in runtime.status() if s.slot == name)


# Stepped


def test_modules_run_at_their_rate(runtime):
    runtime.advance(1.0)
    assert runtime.now == 1.0
    assert (status(runtime, "counter").steps, status(runtime, "reader").steps) == (100, 50)
    assert status(runtime, "counter").actual_hz == pytest.approx(100)
    assert runtime.slots["reader"].current.log[:3] == [
        (0.0, 1, True),
        (0.02, 3, True),
        (0.04, 5, True),
    ]


def test_waiting_threads_never_spin(runtime):
    """Windows rounds the time they wait down to whole milliseconds."""
    before = sys.getswitchinterval()
    with runtime:
        assert round(1e6 * sys.getswitchinterval()) >= 1000
    assert sys.getswitchinterval() == before


def test_small_advances_add_up(runtime):
    for _ in range(300):
        runtime.advance(1 / 300)
    assert status(runtime, "counter").steps == 100


def test_the_rate_can_change(runtime):
    runtime.advance(0.5)
    runtime.slots["counter"].tune(rate_hz=10)
    runtime.advance(1.0)
    assert status(runtime, "counter").steps == 60
    assert np.diff(runtime.slots["counter"].current.times[-9:]) == pytest.approx(0.1)


def test_switching_keeps_the_topic_and_the_state(runtime):
    runtime.advance(0.1)
    runtime.slots["counter"].switch("down")
    runtime.advance(0.04)
    assert runtime.read("count").value == 10 - 4
    assert runtime.read("count").count == 14


def test_a_crash_stops_one_module_until_it_is_replaced(runtime):
    runtime.slots["counter"].switch("crash")
    runtime.advance(0.1)
    counter = status(runtime, "counter")
    assert (counter.state, counter.error) == ("failed", "RuntimeError: wheel fell off")
    assert status(runtime, "reader").steps == 5
    assert runtime.read("count") is None
    runtime.slots["counter"].switch("up")
    runtime.advance(0.1)
    assert status(runtime, "counter").error == ""
    assert runtime.read("count").value == 10


def test_a_paused_module_can_be_tuned(runtime):
    runtime.advance(0.1)
    runtime.pause("counter")
    runtime.slots["counter"].tune(by=5)
    runtime.advance(0.1)
    assert status(runtime, "counter").state == "paused"
    assert runtime.slots["counter"].params.by == 5
    assert runtime.read("count").value == 10
    assert runtime.slots["reader"].current.log[-1][2] is False
    runtime.resume("counter")
    runtime.advance(0.01)
    assert runtime.read("count").value == 15


def test_mistakes_in_wiring_are_refused(runtime):
    with pytest.raises(WiringError, match="already a module called 'counter'"):
        runtime.add("counter", Counter)
    with pytest.raises(WiringError, match="'second' cannot write topic 'count'"):
        runtime.add("second", COUNTERS, "up")
    with pytest.raises(LookupError, match="no topic called 'nothing'"):
        runtime.read("nothing")
    assert list(runtime.slots) == ["counter", "reader"]


def test_undeclared_outputs_fail_the_module():
    class Leaky(Module):
        def step(self, inputs, now):
            return {"surprise": 1}

    runtime = Runtime()
    runtime.add("leaky", Leaky)
    runtime.advance(0.1)
    assert "'surprise' is not one of" in status(runtime, "leaky").error


def test_inputs_nobody_writes_are_listed():
    runtime = Runtime()
    runtime.add("reader", Reader)
    assert runtime.unwritten() == {"reader": ["count"]}
    runtime.add("counter", Counter)
    assert runtime.unwritten() == {}


def test_a_late_step_is_caught_up_and_missed_ones_are_skipped():
    schedule = Schedule(0.0)
    assert schedule.next(10, now=0.15) == pytest.approx(0.1)
    assert schedule.next(10, now=0.55) == pytest.approx(0.5)
    assert schedule.skipped == 3
    assert schedule.next(10, now=0.55) == pytest.approx(0.6)


# Live. Shared test machines stall now and then, so the limits here are loose.


def wait_for(condition, seconds=5.0):
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        if condition():
            return
        time.sleep(0.005)
    raise AssertionError("did not happen in time")


def test_live_modules_are_tuned_and_swapped_while_running(runtime):
    interval = sys.getswitchinterval()
    counter = runtime.slots["counter"]
    with runtime:
        time.sleep(1.0)
        before = status(runtime, "counter")
        assert before.state == "running"
        assert before.steps + before.skipped == pytest.approx(runtime.now * 100, abs=20)
        counter.tune(by=1000)
        wait_for(lambda: runtime.read("count").value > 1000)
        counter.switch("down")
        wait_for(lambda: counter.entry == "down")
        high = runtime.read("count").value
        counter.tune(by=1000)
        wait_for(lambda: runtime.read("count").value < high - 1000)
        assert status(runtime, "reader").state == "running"
    assert status(runtime, "counter").state == "stopped"
    assert sys.getswitchinterval() == interval


def test_stopping_does_not_wait_for_a_slow_module():
    class Slow(Counter):
        class Params(ModuleParams):
            rate_hz: float = rate(0.1)

        def step(self, inputs, now):
            return {"count": 1}

    runtime = Runtime()
    runtime.add("slow", Slow)
    runtime.start()
    wait_for(lambda: runtime.read("count"))
    began = time.perf_counter()
    runtime.stop()
    assert time.perf_counter() - began < 1.0


def test_time_and_modules_carry_on_after_a_restart(runtime):
    with runtime:
        wait_for(lambda: runtime.read("count"))
        with pytest.raises(RuntimeError, match="stop the runtime"):
            runtime.advance(1)
        with pytest.raises(RuntimeError, match="already running"):
            runtime.start()
        runtime.add("late", type("Late", (Module,), {"step": lambda self, inputs, now: None}))
        wait_for(lambda: status(runtime, "late").steps)
    stopped_at, count = runtime.now, runtime.read("count").value
    runtime.advance(0.1)
    assert runtime.now == pytest.approx(stopped_at + 0.1)
    assert runtime.read("count").value == pytest.approx(count + 10, abs=1)


class Port(Counter):
    """Holds something from its first step on."""

    held: ClassVar = []

    def step(self, inputs, now):
        if not self.held:
            self.held.append(self)
        if self.params.by == 0:
            raise RuntimeError("wheel fell off")
        return super().step(inputs, now)

    def close(self):
        self.held.clear()


def test_modules_let_go_when_the_runtime_stops_and_can_start_again():
    runtime = Runtime()
    runtime.add("port", Port)
    for _ in range(2):
        with runtime:
            wait_for(lambda: Port.held)
        assert Port.held == []


def test_a_module_that_failed_lets_go():
    runtime = Runtime()
    port = runtime.add("port", Port)
    runtime.advance(0.1)
    assert Port.held
    port.tune(by=0)
    runtime.advance(0.1)
    assert status(runtime, "port").state == "failed"
    assert Port.held == []


def test_waiting_for_a_slow_module_to_stop_does_not_make_the_others_late(runtime):
    stepping = threading.Event()

    class Slow(Module):
        def step(self, inputs, now):
            stepping.set()
            time.sleep(0.1)

    with runtime:
        wait_for(lambda: runtime.read("count"))
        runtime.add("slow", Slow)
        assert stepping.wait(2.0)
    counter = runtime.slots["counter"].current
    before = len(counter.times)
    runtime.advance(0.1)
    assert len(counter.times) - before == pytest.approx(10, abs=1)
    assert np.diff(counter.times[before:]) == pytest.approx(0.01)


def test_time_can_speed_up_and_slow_down(runtime):
    with runtime:
        for speed in (4.0, 0.25):
            runtime.set_speed(speed)
            before, began = runtime.now, time.perf_counter()
            time.sleep(0.5)
            passed = time.perf_counter() - began
            assert runtime.now - before == pytest.approx(speed * passed, rel=0.1)
        counter = status(runtime, "counter")
        assert counter.steps + counter.skipped == pytest.approx(runtime.now * 100, rel=0.2)
    with pytest.raises(ValueError, match="speed must be 0 to"):
        runtime.set_speed(-1.0)


def test_frozen_time_takes_changes_and_steps_only_when_asked(runtime):
    counter = runtime.slots["counter"]
    with runtime:
        wait_for(lambda: runtime.read("count"))
        runtime.set_speed(0.0)
        time.sleep(0.05)
        now, count = runtime.now, runtime.read("count").value
        counter.tune(by=5)
        wait_for(lambda: counter.params.by == 5)
        assert (runtime.now, runtime.read("count").value) == (now, count)
        runtime.refresh("counter", "reader")
        assert (runtime.now, runtime.read("count").value) == (now, count + 5)
        assert runtime.read("seen").value[-1][1] == count + 5
        runtime.set_speed(1.0)
        wait_for(lambda: runtime.read("count").value > count + 5)


def test_the_app_can_write_a_topic(runtime):
    runtime.publish("wind", 3.0)
    runtime.publish("wind", 4.0)
    assert runtime.read("wind").value == 4.0
    assert runtime.read("wind").count == 2
    with pytest.raises(WiringError, match="'counter' already does"):
        runtime.publish("count", 1)


def test_the_timeline_and_load_show_where_time_goes():
    class Busy(Module):
        def step(self, inputs, now):
            end = time.perf_counter() + 0.01
            while time.perf_counter() < end:
                pass

    runtime = Runtime()
    runtime.add("busy", Busy)
    with runtime:
        time.sleep(0.5)
        steps = runtime.timeline(0.2)["busy"]
        assert 3 <= len(steps) <= 11
        assert all(taken >= 0.01 for _, taken in steps)
        assert steps == sorted(steps)
        assert 0.3 < status(runtime, "busy").load < 0.9


def test_many_threads_can_tune_one_module(runtime):
    counter = runtime.slots["counter"]

    def tune(name, values):
        for value in values:
            counter.tune(**{name: value})

    with runtime:
        threads = [
            threading.Thread(target=tune, args=("by", range(1, 201))),
            threading.Thread(target=tune, args=("rate_hz", range(301, 501))),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        wait_for(lambda: (counter.params.by, counter.params.rate_hz) == (200, 500))


class Notes(Watcher):
    """Keeps all that a runtime tells it."""

    def __init__(self):
        self.steps, self.changes, self.failures, self.ends = [], [], [], 0

    def stepped(self, step):
        self.steps.append(step)

    def changed(self, change):
        self.changes.append(change)

    def failed(self, slot, now, error):
        self.failures.append((slot, error))

    def stopped(self):
        self.ends += 1


def test_a_watcher_hears_of_every_step_and_change(runtime):
    runtime.advance(0.1)
    notes = Notes()
    runtime.watch(notes)
    runtime.watch(notes)  # once is enough
    before = runtime.read("count").count
    runtime.advance(0.1)
    steps = [one for one in notes.steps if one.slot == "counter"]
    assert [one.wrote["count"].count for one in steps] == list(
        range(before + 1, runtime.read("count").count + 1)
    )
    assert all(one.took >= 0 for one in steps)
    for one in notes.steps:
        if one.slot == "reader":  # it says which value was read
            assert one.wrote["seen"].value[-1][1] == one.read["count"].value
    orders = [one.order for one in notes.steps]
    assert orders == sorted(set(orders))

    runtime.slots["counter"].tune(by=5)
    runtime.advance(0.05)
    runtime.slots["counter"].switch("down")
    runtime.advance(0.05)
    tuned, switched = notes.changes
    assert (tuned.slot, tuned.entry, tuned.params.by, tuned.replaced) == ("counter", "up", 5, False)
    assert (switched.entry, switched.replaced, switched.handed_over) == ("down", True, True)
    assert steps[-1].order < tuned.order < switched.order

    runtime.unwatch(notes)
    count = len(notes.steps)
    runtime.advance(0.1)
    assert len(notes.steps) == count


def test_a_watcher_hears_of_failures_and_the_end():
    notes = Notes()
    runtime = Runtime()
    runtime.watch(notes)
    runtime.add("crash", Crash)
    runtime.add("reader", Reader)
    with runtime:
        wait_for(lambda: notes.failures and notes.steps)
        assert notes.ends == 0
    assert notes.ends == 1
    assert notes.failures[0][0] == "crash"
    assert "wheel fell off" in notes.failures[0][1]


def test_a_watcher_that_fails_does_not_stop_the_modules(runtime):
    class Bad(Notes):
        def stepped(self, step):
            raise RuntimeError("no more paper")

    runtime.watch(Bad())
    notes = Notes()
    runtime.watch(notes)
    runtime.advance(0.5)
    assert runtime.read("count").count == pytest.approx(50, abs=1)
    assert not status(runtime, "counter").error
    assert len(notes.steps) > 60  # the others still hear of it
