from typing import Literal

import pytest

from pyssarv.core import Component, ConfigError, Family, ParamError, Params, Slot, param


class Shape(Component):
    class Params(Params):
        size: float = param(1.0, min=0.0, max=10.0)
        sides: int = param(4)
        color: str = param("red", shared=True)

    def __init__(self, params=None):
        super().__init__(params)
        self.count = 0
        self.changes = []

    def params_changed(self, old):
        self.changes.append((old.size, self.params.size))

    def hand_over(self):
        return {"count": self.count}

    def take_over(self, state):
        self.count = state.get("count", 0)


SHAPES = Family("shape", Shape)
SHAPES.register("box")(type("Box", (Shape,), {}))
SHAPES.register("disc")(type("Disc", (Shape,), {}))


@pytest.fixture
def slot(store):
    return Slot("shape", SHAPES, "box", store)


def test_tuning_applies_at_the_next_update(slot):
    slot.tune(size=2)
    slot.tune(sides=6)
    assert slot.params == Shape.Params()
    assert slot.update() is False
    assert (slot.params.size, slot.params.sides) == (2.0, 6)
    assert slot.current.changes == [(1.0, 2.0)]
    slot.update()
    assert len(slot.current.changes) == 1


def test_a_refused_change_leaves_everything_as_it_was(slot):
    slot.tune(size=2)
    with pytest.raises(ParamError):
        slot.tune(size=99, sides=6)
    slot.update()
    assert (slot.params.size, slot.params.sides) == (2.0, 4)


def test_switching_hands_over_state(slot):
    slot.current.count = 5
    slot.switch("disc")
    assert slot.entry == "box"
    assert slot.update() is True
    assert (slot.entry, slot.current.count) == ("disc", 5)
    slot.switch("disc")
    slot.update(hand_over=False)
    assert slot.current.count == 0


def test_the_old_component_lets_go_before_the_new_one_is_used(slot):
    old, closed = slot.current, []
    old.close = lambda: closed.append(old)
    slot.switch("disc")
    assert closed == []
    slot.update()
    assert closed == [old]


def test_a_component_that_cannot_close_is_still_replaced(slot):
    slot.current.close = lambda: 1 / 0
    slot.switch("disc")
    assert slot.update() is True
    assert slot.entry == "disc"


def test_each_entry_keeps_its_values(slot):
    slot.tune(size=2)
    slot.switch("disc")
    slot.tune(size=7)  # goes to the disc, which is on its way in
    slot.update()
    assert (slot.entry, slot.params.size) == ("disc", 7.0)
    slot.switch("box")
    slot.update()
    assert (slot.entry, slot.params.size) == ("box", 2.0)
    slot.switch("box", Shape.Params(size=3))
    slot.update()
    assert slot.params.size == 3.0


def test_shared_values_stay_when_another_entry_takes_over(slot, store):
    slot.tune(size=2, color="blue")
    slot.switch("disc")
    slot.update()
    assert (slot.params.size, slot.params.color) == (1.0, "blue")
    slot.tune(color="green")
    slot.save()
    slot.tune(color="black")
    slot.switch("box")
    slot.update()
    assert (slot.params.size, slot.params.color) == (2.0, "black")
    slot.switch("box", Shape.Params(color="white"))
    slot.update()
    assert slot.params.color == "white"


def test_a_shared_value_that_the_new_entry_cannot_have_is_left_behind():
    class Plain(Shape):
        class Params(Shape.Params):
            color: Literal["red", "blue"] = param("red", shared=True)

    shapes = Family("shape", Shape)
    shapes.register("any")(type("Any", (Shape,), {}))
    shapes.register("plain")(Plain)
    for color, kept in (("blue", "blue"), ("green", "red")):
        slot = Slot("shape", shapes, "any")
        slot.tune(size=2, color=color)
        slot.switch("plain")
        slot.update()
        assert (slot.entry, slot.params.color) == ("plain", kept)


def test_save_load_and_presets(slot, store):
    slot.tune(size=2)
    slot.save()
    slot.tune(size=3)
    slot.save(preset="big")
    assert slot.presets() == ["big"]
    assert slot.load().size == 2.0
    slot.update()
    assert slot.params.size == 2.0
    slot.load("big")
    slot.update()
    assert slot.params.size == 3.0
    assert Slot("other", SHAPES, "box", store).params.size == 2.0


def test_saving_needs_a_folder():
    with pytest.raises(ConfigError, match="no config folder"):
        Slot("shape", SHAPES, "box").save()


def test_a_component_that_cannot_hand_over_is_still_replaced(slot):
    slot.current.hand_over = lambda: 1 / 0
    slot.switch("disc")
    assert slot.update() is True
    assert (slot.entry, slot.current.count) == ("disc", 0)
