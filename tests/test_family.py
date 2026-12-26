import sys

import pytest

from pyssarv.core import Component, Family, ParamError, Params, UnknownEntry, param

GOOD = """
from pyssarv.core import Component
from {package} import THINGS

@THINGS.register("good")
class Good(Component):
    '''Works fine.

    More detail.'''
"""


@pytest.fixture
def package(tmp_path, monkeypatch):
    """A family in a package folder, with one good file and one broken one."""
    name = f"family_{tmp_path.name}".replace("-", "_")
    folder = tmp_path / name
    folder.mkdir()
    (folder / "__init__.py").write_text(
        "from pyssarv.core import Component, Family\n"
        "THINGS = Family('thing', Component, package=__name__)\n"
    )
    (folder / "good.py").write_text(GOOD.format(package=name))
    (folder / "broken.py").write_text("import nothing_called_this\n")
    (folder / "_private.py").write_text("raise RuntimeError('never imported')\n")
    monkeypatch.syspath_prepend(tmp_path)
    yield name
    for module in [m for m in sys.modules if m.startswith(name)]:
        del sys.modules[module]


def test_a_file_adds_an_entry_and_a_broken_one_is_kept_apart(package):
    things = __import__(package).THINGS
    assert things.names() == ["good"]
    assert things.about("good") == "Works fine."
    assert list(things.failed) == ["broken"]
    with pytest.raises(UnknownEntry, match="'broken' failed to load: ModuleNotFoundError"):
        things.get("broken")
    with pytest.raises(UnknownEntry, match=r"no thing called 'other' \(available: good\)"):
        things.get("other")


def test_installed_packages_can_add_entries(monkeypatch):
    family = Family("thing", Component)

    class Point:
        name = "extra"

        @staticmethod
        def load():
            family.register("extra")(type("Extra", (Component,), {}))

    monkeypatch.setattr(
        "pyssarv.core.family.entry_points",
        lambda group: [Point] if group == "pyssarv.thing" else [],
    )
    assert family.names() == ["extra"]


def test_register_refuses_mistakes():
    family = Family("thing", Component)
    family.register("one")(Component)
    with pytest.raises(ValueError, match="'one' is already"):
        family.register("one")(Component)
    with pytest.raises(ValueError, match="lowercase"):
        family.register("../one")
    with pytest.raises(TypeError, match="str is not a Component"):
        family.register("two")(str)


def test_parameters_must_belong_to_the_entry():
    class Other(Params):
        x: float = param(1.0)

    class Thing(Component):
        class Params(Params):
            y: float = param(1.0)

    family = Family.single("thing", Thing)
    assert family.create("thing", Thing.Params(y=2.0)).params.y == 2.0
    with pytest.raises(ParamError, match="not for thing 'thing'"):
        family.create("thing", Other())
