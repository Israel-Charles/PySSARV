import ast
import re
from pathlib import Path

import pytest

import pyssarv

REPO = Path(__file__).parents[1]
CODE = REPO / "src" / "pyssarv"
LOCAL_ONLY = ("notes.md", "thoughts.md")
PAGES = sorted(
    page
    for pattern in ("*.md", "docs/*.md", "guides/**/*.md")
    for page in REPO.glob(pattern)
    if page.name not in LOCAL_ONLY
)


def prose(page):
    """A page's text without its code blocks."""
    return re.sub(r"^```.*?^```", "", page.read_text(encoding="utf-8"), flags=re.S | re.M)


def anchors(page):
    """The names GitHub gives to a page's headings."""
    titles = re.findall(r"^#+ (.+)$", prose(page), re.M)
    return {re.sub(r"[^\w\- ]", "", title.lower()).replace(" ", "-") for title in titles}


@pytest.fixture
def run_guide(tmp_path, monkeypatch, capsys):
    """Runs a guide's Python blocks as one script. Gives its text, names and printed lines."""
    monkeypatch.chdir(tmp_path)

    def run(name):
        path = REPO / name
        text = path.read_text(encoding="utf-8")
        code = "\n".join(re.findall(r"```python\n(.*?)```", text, re.S))
        names = {"__name__": "guide"}
        exec(compile(code, str(path), "exec"), names)
        return text, names, capsys.readouterr().out.splitlines()

    return run


def test_the_core_guide_works_as_written(tmp_path, run_guide):
    text, names, (speed, throttle, faster, swapped, closest) = run_guide("docs/core.md")
    assert abs(float(speed) - 3.0) < 0.2
    assert throttle == "{'throttle': 1.0}"
    assert abs(float(faster) - 5.0) < 0.2
    entry, value = swapped.split()
    assert entry == "proportional"
    assert 1.0 < float(value) < 2.0
    assert closest == "1.0"

    names["controller"].update()
    assert names["controller"].params.gain == 2.0
    saved = (tmp_path / "config" / "controller" / "proportional.toml").read_text()
    assert saved == re.search(r"```toml\n(# Steps.*?)```", text, re.S)[1]


def test_the_simulator_guide_works_as_written(run_guide):
    _, names, printed = run_guide("docs/simulator.md")
    speed, beams, contacts, contacts_with_brakes, helping, contacts_of_driver, points = printed
    assert abs(float(speed) - 1.5) < 0.05
    assert (beams, contacts, points) == ("1081", "0", "50")
    assert (contacts_with_brakes, helping) == ("0", "('brake_assist',)")
    assert contacts_of_driver == "0"
    assert names["sim"].runtime.slots["driver"].entry == "more_room"
    assert names["sim"].runtime.read("control").value.source == "driver"
    brakes = names["sim"].runtime.slots["brake_assist"]
    assert (brakes.entry, brakes.params.mode) == ("ittc", "on")


def test_the_car_guide_works_as_written(run_guide):
    assert run_guide("docs/car.md")[2] == ["1081", "11.8", "0.0"]


def test_the_recording_guide_works_as_written(run_guide):
    _, _, printed = run_guide("docs/recording.md")
    assert printed == [
        "first try 0", "True", "2000", "800", "faster from here 10.0", "True",
        "['driver: speed 2 \u2192 1.5']", "3.0 then, 1.5 now",
    ]  # fmt: skip


def test_the_braking_guide_works_as_written(run_guide):
    _, _, printed = run_guide("guides/safety/emergency_braking.md")
    assert printed == ["True", "0", "0"]


def test_the_steering_guide_works_as_written(run_guide):
    _, _, printed = run_guide("guides/safety/steering_assist.md")
    assert printed == ["True", "0", "0"]


def test_the_recovery_guide_works_as_written(run_guide):
    _, _, printed = run_guide("guides/safety/recovery.md")
    stuck, recovered, helped = printed
    assert (stuck, helped) == ("9", "True")
    assert abs(int(recovered) - 28) <= 3  # differs a little between processors


def test_the_guide_to_all_assists_works_as_written(run_guide):
    _, _, printed = run_guide("guides/safety/all_together.md")
    assert printed[0] == "(9, 2, [])"
    distance, contacts, helped = ast.literal_eval(printed[1])
    assert abs(distance - 60) <= 5  # differs a little between processors
    assert (contacts, helped) == (0, ["brake_assist", "steer_assist"])


def test_the_guide_to_wall_following_works_as_written(run_guide):
    _, _, printed = run_guide("guides/reactive/wall_following.md")
    assert printed == ["True", "0", "0"]


def test_the_guide_to_gaps_works_as_written(run_guide):
    _, _, printed = run_guide("guides/reactive/following_gaps.md")
    assert printed == ["0", "0", "0"]


def test_the_guide_to_the_potential_field_works_as_written(run_guide):
    _, _, printed = run_guide("guides/reactive/potential_field.md")
    assert printed == ["0", "0"]


@pytest.mark.parametrize("page", PAGES, ids=lambda page: str(page.relative_to(REPO)))
def test_links_and_pictures_lead_somewhere(page):
    text = prose(page)
    targets = re.findall(r"\]\(([^)\s]+)\)", text) + re.findall(
        r'(?:src|srcset|href)="([^"]+)"', text
    )
    for target in targets:
        if re.match(r"[a-z]+:", target):
            continue
        name, _, anchor = target.partition("#")
        found = (page.parent / name).resolve() if name else page
        if found.is_relative_to(CODE):  # in the installed package, as a release has no src/
            found = Path(pyssarv.__file__).parent / found.relative_to(CODE)
        assert found.exists(), target
        assert found.name not in LOCAL_ONLY, target
        if anchor and found.suffix == ".md":
            assert anchor in anchors(found), target


def test_every_figure_has_a_light_and_a_dark_version_and_is_used():
    shown = "".join(page.read_text(encoding="utf-8") for page in REPO.glob("guides/**/*.md"))
    figures = sorted(path.name for path in REPO.glob("guides/figures/*.svg"))
    assert figures
    for name in figures:
        other = (
            name.replace(".dark.", ".light.")
            if ".dark." in name
            else name.replace(".light.", ".dark.")
        )
        assert other in figures, name
        assert f"figures/{name}" in shown, name
