import math

import numpy as np
import pytest
import yaml
from PIL import Image

from pyssarv.maps import (
    MapError,
    MapFolder,
    Track,
    TrackOptions,
    generate,
    import_track,
    load_track,
)
from pyssarv.messages import Pose


@pytest.fixture
def folder(tmp_path):
    return MapFolder(tmp_path)


def write_map(folder, name="room", gray=None, image="room.png", **changes):
    """A map file as ROS writes it: 4 x 3 cells, free except for a wall along the bottom."""
    if gray is None:
        gray = np.full((3, 4), 254, dtype=np.uint8)
        gray[2] = 0
    folder.mkdir(exist_ok=True)
    Image.fromarray(gray).save(folder / "room.png")
    info = {
        "image": image,
        "resolution": 0.5,
        "origin": [-1.0, -2.0, 0.0],
        "negate": 0,
        "occupied_thresh": 0.65,
        "free_thresh": 0.196,
    } | changes
    path = folder / f"{name}.yaml"
    path.write_text(
        yaml.safe_dump({key: value for key, value in info.items() if value is not None})
    )
    return path


def test_a_ros_map_loads_the_right_way_up(tmp_path):
    track = load_track(write_map(tmp_path))
    assert track.name == "room"
    assert track.origin == Pose(-1.0, -2.0, 0.0)
    assert not track.free[0].any()  # the lowest row is the bottom of the image
    assert track.free[1:].all()
    assert list(track.is_free(np.array([[0.0, -1.8], [0.0, -1.4], [5.0, 0.0]]))) == [
        False,
        True,
        False,
    ]


@pytest.mark.parametrize(
    "image", ["/home/someone/maps/room.png", r"C:\maps\room.png", "gone.png", None]
)
def test_an_image_path_from_another_computer_is_found_beside_the_map(tmp_path, image):
    assert load_track(write_map(tmp_path, image=image)).free.sum() == 8


def test_unknown_gray_is_never_free(tmp_path):
    gray = np.array([[254, 205, 0]], dtype=np.uint8)
    track = load_track(write_map(tmp_path, gray=gray, free_thresh=0.25))
    assert track.free.tolist() == [[True, False, False]]


def test_negated_maps(tmp_path):
    gray = np.array([[0, 255]], dtype=np.uint8)
    assert load_track(write_map(tmp_path, gray=gray, negate=1)).free.tolist() == [[True, False]]


@pytest.mark.parametrize(
    ("changes", "problem"),
    [
        ({"resolution": None}, "resolution is missing"),
        ({"resolution": 0.0}, "resolution must be above 0"),
        ({"resolution": "wide"}, "could not convert"),
        ({"origin": [0.0, 1.0]}, "not enough values"),
        ({"mode": "raw"}, "mode 'raw' is not supported"),
        ({"free_thresh": 0.0}, "no free space"),
    ],
)
def test_a_broken_map_file_says_what_is_wrong(tmp_path, changes, problem):
    with pytest.raises(MapError, match=problem):
        load_track(write_map(tmp_path, **changes))


def test_a_saved_map_reads_the_same_here_and_in_the_f1tenth_gym(folder):
    track = generate(TrackOptions(seed=3), "loop")
    path = folder.save(track)
    again = folder.load("loop")
    assert (again.free == track.free).all()
    assert (again.origin, again.resolution) == (track.origin, track.resolution)
    assert np.allclose(again.start_line, track.start_line, atol=1e-3)
    assert np.allclose(again.centerline, track.centerline, atol=1e-3)

    # The gym takes the image from the name of the YAML file, and 128 as the limit.
    image = np.array(Image.open(str(path).removesuffix(".yaml") + ".png"))[::-1]
    info = yaml.safe_load(path.read_text())
    assert ((image > 128) == track.free).all()
    assert set(np.unique(image)) == {0, 255}
    assert (info["resolution"], info["origin"]) == (track.resolution, list(track.origin))


def test_the_folder_lists_both_layouts_and_keeps_existing_maps(tmp_path, folder):
    write_map(tmp_path, name="flat")
    write_map(tmp_path / "Monza", name="Monza_map")
    assert folder.names() == ["flat", "Monza"]
    assert folder.load("Monza").free.sum() == 8
    with pytest.raises(MapError, match="already a map called 'flat'"):
        folder.save(Track("flat", np.ones((2, 2), dtype=bool), 0.1))
    with pytest.raises(MapError, match="not a usable map name"):
        folder.save(Track("../flat", np.ones((2, 2), dtype=bool), 0.1))
    with pytest.raises(MapError, match=r"no map called 'spa' \(available: flat, Monza\)"):
        folder.load("spa")


def test_moving_the_start_line_keeps_the_rest_of_the_file(tmp_path, folder):
    path = write_map(tmp_path, name="flat")
    extras = path.with_suffix(".toml")
    extras.write_text('# mine\nnote = "keep"\n')
    folder.save_start_line("flat", ((0.0, -0.5), (0.0, -1.4)))
    assert extras.read_text().startswith('# mine\nnote = "keep"\n')
    assert folder.load("flat").start == Pose(0.0, pytest.approx(-0.95), 0.0)


def test_a_start_line_in_a_wall_is_not_used():
    free = np.zeros((20, 20), dtype=bool)
    free[8:12, 2:18] = True
    line = ((0.05, 0.1), (0.15, 0.1))
    track = Track("t", free, 0.1, start_line=line)
    assert track.is_free(np.array(track.start[:2]))
    assert abs(math.sin(track.start.heading)) < 0.1  # along the corridor


@pytest.mark.parametrize("ending", ["pgm", "tiff", "png"])
def test_a_bare_image_needs_only_its_resolution(tmp_path, ending):
    path = tmp_path / f"hall.{ending}"
    Image.fromarray(np.array([[255, 255], [0, 255]], dtype=np.uint8)).save(path)
    with pytest.raises(MapError, match="needs its resolution"):
        import_track(path)
    track = import_track(path, resolution=0.5)
    assert track.free.tolist() == [[False, True], [True, True]]
    assert track.origin == Pose(-0.5, -0.5, 0.0)


def test_a_turned_map_puts_points_in_the_right_cells():
    free = np.zeros((2, 4), dtype=bool)
    free[1, 3] = True
    track = Track("turned", free, 1.0, Pose(10.0, 20.0, math.pi / 2))
    assert track.is_free(np.array([10.0 - 1.5, 20.0 + 3.5]))
    assert track.start[:2] == pytest.approx((8.5, 23.5))


@pytest.mark.parametrize("heading", [0.0, 1.0])
def test_depth_is_the_distance_to_the_edge_of_a_wall(backend, heading):
    free = np.ones((20, 40), dtype=bool)
    free[:, 30:] = False  # a wall from 3 m on
    origin = Pose(5.0, -2.0, heading)
    track = Track("wall", free, 0.1, origin)
    points = np.array([(2.5, 1.0), (2.93, 1.02), (3.0, 1.0), (3.27, 0.98)])
    assert track.depth(origin.to_map(points)) == pytest.approx([-0.5, -0.07, 0.0, 0.27])
    ways = track.way_out(origin.to_map(points[1:]))
    assert ways == pytest.approx(np.tile([-math.cos(heading), -math.sin(heading)], (3, 1)))


@pytest.mark.parametrize("bends", [0.0, 0.7, 1.0])
@pytest.mark.parametrize("seed", range(4))
def test_generated_tracks_are_loops_a_car_can_drive(seed, bends):
    options = TrackOptions(seed=seed, bends=bends)
    track = generate(options)
    assert (generate(options).free == track.free).all()
    line = track.centerline
    steps = np.linalg.norm(np.roll(line, -1, axis=0)[:, :2] - line[:, :2], axis=1)
    assert steps.sum() == pytest.approx(options.length, rel=0.02)
    assert track.clearance(line[:, :2]).min() > options.width / 2 - 0.1
    ahead = line[5, :2] - line[0, :2]
    assert abs(math.atan2(ahead[1], ahead[0]) - track.start.heading) % math.tau < 0.2


def test_options_that_cannot_work_say_so():
    with pytest.raises(MapError, match="make it longer or narrower"):
        generate(TrackOptions(length=20.0, width=5.0))
