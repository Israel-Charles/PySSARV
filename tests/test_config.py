import tomllib

import pytest

from pyssarv.core import ConfigError, Params, param


class Example(Params):
    speed: float = param(2.0, min=0.0, max=5.0, unit="m/s", help="Top speed.")
    count: int = param(3)


def test_a_missing_file_gives_the_defaults(store):
    assert store.load("driver/example", Example) == Example()
    assert store.presets("driver/example") == []


def test_a_new_file_explains_each_value(store):
    path = store.save("driver/example", Example(speed=3.5))
    assert path == store.folder / "driver" / "example.toml"
    assert path.read_text() == "# Top speed. (m/s, 0 to 5)\nspeed = 3.5\n# count\ncount = 3\n"
    assert store.load("driver/example", Example).speed == 3.5


def test_saving_keeps_comments_order_and_presets(store):
    path = store.path("example")
    path.parent.mkdir(parents=True)
    path.write_text("# mine\ncount = 1  # keep\n\n[presets.wet]\nspeed = 1.0\n")
    store.save("example", Example(speed=4.0, count=9))
    text = path.read_text()
    assert text.startswith("# mine\ncount = 9  # keep\n")
    assert tomllib.loads(text) == {"count": 9, "speed": 4.0, "presets": {"wet": {"speed": 1.0}}}


def test_presets_are_separate_from_the_saved_values(store):
    store.save("example", Example(speed=2.5))
    store.save("example", Example(speed=1.0), preset="wet track")
    store.save("example", Example(speed=4.0), preset="dry")
    assert store.presets("example") == ["dry", "wet track"]
    assert store.load("example", Example).speed == 2.5
    assert store.load("example", Example, preset="wet track").speed == 1.0
    with pytest.raises(ConfigError, match="no preset called 'snow'"):
        store.load("example", Example, preset="snow")


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("speed = 9.0", r"example\.toml: speed: "),
        ("sped = 1.0", r"example\.toml: sped: unknown parameter"),
        ("speed = ", r"example\.toml: "),
        ("presets = 3", r"example\.toml: presets"),
    ],
)
def test_a_bad_file_is_named_in_the_error(store, text, message):
    store.folder.mkdir()
    store.path("example").write_text(text)
    with pytest.raises(ConfigError, match=message):
        store.load("example", Example)


@pytest.mark.parametrize("text", ["speed = ", "presets = 3"])
def test_saving_over_a_broken_file_leaves_it_alone(store, text):
    store.folder.mkdir()
    store.path("example").write_text(text)
    with pytest.raises(ConfigError):
        store.save("example", Example())
    assert store.path("example").read_text() == text
