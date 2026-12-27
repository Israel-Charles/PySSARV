"""Maps on disk, in the format shared with ROS and the F1TENTH tools."""

from __future__ import annotations

import dataclasses
import math
import re
import tomllib
from pathlib import Path, PureWindowsPath
from typing import Any

import numpy as np
import tomlkit
import yaml
from PIL import Image

from pyssarv.maps.track import Line, MapError, Track
from pyssarv.messages import Pose

IMAGE_TYPES = (".png", ".pgm", ".tiff", ".tif", ".bmp", ".jpg", ".jpeg")
_UNKNOWN_GRAY = 205  # what ROS map savers write where nothing was seen
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")


class MapFolder:
    """The maps in a folder: `<name>/<name>.yaml` each, or YAML files side by side."""

    def __init__(self, folder: str | Path) -> None:
        self.folder = Path(folder)

    def names(self) -> list[str]:
        return sorted(self._files(), key=str.lower)

    def load(self, name: str) -> Track:
        files = self._files()
        if name not in files:
            raise MapError(
                f"no map called '{name}' (available: {', '.join(self.names()) or 'none'})"
            )
        return load_track(files[name])

    def save(self, track: Track, replace: bool = False) -> Path:
        """Write a map to its own folder. Returns the path of its YAML file."""
        check_name(track.name)
        if track.name in self._files() and not replace:
            raise MapError(f"there is already a map called '{track.name}'")
        return save_track(track, self.folder / track.name)

    def save_start_line(self, name: str, line: Line) -> None:
        """Change where a map starts, leaving its other files alone."""
        files = self._files()
        if name not in files:
            raise MapError(f"'{name}' is not saved, so its start cannot be either")
        _write_extras(files[name], line)

    def _files(self) -> dict[str, Path]:
        found: dict[str, Path] = {}
        for path in sorted([*self.folder.glob("*.yaml"), *self.folder.glob("*/*.yaml")]):
            found.setdefault(_track_name(path), path)
        return found


def check_name(name: str) -> None:
    if not _NAME.fullmatch(name):
        raise MapError(f"'{name}' is not a usable map name: use letters, digits, _ and -")


def load_track(path: str | Path) -> Track:
    """Read a map from its YAML file, with its start line and centerline if they are there."""
    path = Path(path)
    try:
        info = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as error:
        raise MapError(f"{path}: {error}") from None
    if not isinstance(info, dict):
        raise MapError(f"{path}: not a map file")
    try:
        resolution = float(info["resolution"])
        x, y, heading = (float(value) for value in info.get("origin", (0.0, 0.0, 0.0)))
        free_below = float(info.get("free_thresh", 0.196))
        negate = bool(int(info.get("negate", 0)))
    except KeyError as error:
        raise MapError(f"{path}: {error.args[0]} is missing") from None
    except (TypeError, ValueError) as error:
        raise MapError(f"{path}: {error}") from None
    if info.get("mode", "trinary") not in ("trinary", "scale"):
        raise MapError(f"{path}: mode '{info['mode']}' is not supported")
    free = _free_cells(read_image(_find_image(path, info.get("image"))), free_below, negate)
    return Track(
        name=_track_name(path),
        free=free,
        resolution=resolution,
        origin=Pose(x, y, heading),
        start_line=_read_extras(path),
        centerline=_read_centerline(path.with_name(f"{_track_name(path)}_centerline.csv")),
    )


def save_track(track: Track, folder: Path) -> Path:
    """Write the image, then the YAML that points at it, then what only PySSARV reads."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{track.name}.yaml"
    image = Image.fromarray(np.where(track.free[::-1], 255, 0).astype(np.uint8))
    image.save(path.with_suffix(".png"))
    if track.centerline is not None:
        np.savetxt(
            folder / f"{track.name}_centerline.csv",
            track.centerline,
            fmt="%.4f",
            delimiter=", ",
            header="x_m, y_m, w_tr_right_m, w_tr_left_m",
        )
    if track.start_line:
        _write_extras(path, track.start_line)
    origin = ", ".join(repr(float(value)) for value in track.origin)
    path.write_text(
        f"image: {track.name}.png\n"
        f"resolution: {float(track.resolution)!r}\n"
        f"origin: [{origin}]\n"
        "negate: 0\n"
        "occupied_thresh: 0.65\n"
        "free_thresh: 0.196\n",
        encoding="utf-8",
        newline="\n",
    )
    return path


def import_track(
    path: str | Path,
    name: str | None = None,
    resolution: float | None = None,
    origin: tuple[float, float] | None = None,
) -> Track:
    """A track from a map's YAML file, or from a bare image and its resolution.

    Light pixels are free. The origin defaults to the middle of the image.
    """
    path = Path(path)
    if path.suffix.lower() in (".yaml", ".yml"):
        track = load_track(path)
        return dataclasses.replace(track, name=name or track.name)
    if resolution is None:
        raise MapError("an image needs its resolution, in meters per pixel")
    free = _free_cells(read_image(path), 0.5, negate=False)
    if origin is None:
        height, width = free.shape
        origin = (-width * resolution / 2, -height * resolution / 2)
    return Track(name or path.stem, free, resolution, Pose(*origin, 0.0))


def read_image(path: Path) -> np.ndarray:
    """Gray levels from 0 to 255, with the top row first."""
    try:
        with Image.open(path) as image:
            if image.mode.startswith(("I", "F")):
                values = np.asarray(image, dtype=float)
                return values / 257 if values.max() > 255 else values
            return np.asarray(image.convert("L"), dtype=float)
    except (OSError, ValueError, Image.DecompressionBombError) as error:
        raise MapError(f"{path}: {error}") from None


def _free_cells(gray: np.ndarray, free_below: float, negate: bool) -> np.ndarray:
    occupied = gray / 255 if negate else 1 - gray / 255
    free = occupied < free_below
    # Some files set the limit so high that the gray for unknown counts as free.
    if np.any(free & (gray != _UNKNOWN_GRAY)):
        free &= gray != _UNKNOWN_GRAY
    return np.ascontiguousarray(free[::-1])


def _find_image(path: Path, name: Any) -> Path:
    """The image a map file names, or the one beside it if that is on another machine."""
    options = []
    if name:
        options += [path.parent / str(name), path.parent / PureWindowsPath(str(name)).name]
    options += [path.with_suffix(ending) for ending in IMAGE_TYPES]
    for option in options:
        if option.is_file():
            return option
    raise MapError(f"{path}: its image '{name}' was not found")


def _track_name(path: Path) -> str:
    return path.stem.removesuffix("_map")


def _read_centerline(path: Path) -> np.ndarray | None:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    try:
        rows = np.loadtxt(text.replace(";", ",").splitlines(), delimiter=",", ndmin=2)
    except ValueError as error:
        raise MapError(f"{path}: {error}") from None
    if rows.shape[1] != 4 or not np.isfinite(rows).all():
        raise MapError(f"{path}: expected the columns x, y, width to the right and to the left")
    return rows


def _read_extras(path: Path) -> Line | None:
    path = path.with_suffix(".toml")
    try:
        line = tomllib.loads(path.read_text(encoding="utf-8")).get("start_line")
        if line is None:
            return None
        left, right = (tuple(float(value) for value in line[end]) for end in ("left", "right"))
        if not (len(left) == len(right) == 2 and math.dist(left, right) > 0):
            raise ValueError("start_line needs two different points")
    except FileNotFoundError:
        return None
    except KeyError as error:
        raise MapError(f"{path}: start_line has no {error.args[0]}") from None
    except (TypeError, ValueError) as error:  # includes TOML and encoding errors
        raise MapError(f"{path}: {error}") from None
    return left, right


def _write_extras(path: Path, line: Line) -> None:
    path = path.with_suffix(".toml")
    document = tomlkit.parse(path.read_text(encoding="utf-8")) if path.exists() else None
    if document is None:
        document = tomlkit.document()
        document.add(tomlkit.comment("The ends of the start line, seen in the driving direction."))
    document["start_line"] = {
        end: [round(float(value), 4) for value in point]
        for end, point in zip(("left", "right"), line, strict=True)
    }
    path.write_text(tomlkit.dumps(document), encoding="utf-8", newline="\n")
