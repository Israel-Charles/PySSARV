"""Messages to the page: JSON with the arrays kept apart, as raw bytes."""

from __future__ import annotations

import io
import json
from typing import Any

import numpy as np
from PIL import Image

from pyssarv.maps import Track
from pyssarv.messages import Scale

_CODES = {"f4": np.dtype("<f4"), "u1": np.dtype("u1"), "u2": np.dtype("<u2"),
          "i2": np.dtype("<i2")}  # fmt: skip


def pack(message: dict[str, Any]) -> bytes:
    """One binary message.

    It holds the length of the JSON, the JSON, then the arrays, each starting at a multiple of 4.
    In the JSON, `{"array": i}` stands for array `i`, and `arrays` lists where each one is.
    """
    arrays: list[np.ndarray] = []
    body = _without_arrays(message, arrays)
    places, offset = [], 0
    for array in arrays:
        places.append([offset, array.size, array.dtype.str[1:]])
        offset += _padded(array.nbytes)
    text = json.dumps(
        {"arrays": places, "message": body}, separators=(",", ":"), allow_nan=False
    ).encode()
    text += b" " * (_padded(len(text)) - len(text))
    parts = [len(text).to_bytes(4, "little"), text]
    for array in arrays:
        parts += [array.tobytes(), bytes(_padded(array.nbytes) - array.nbytes)]
    return b"".join(parts)


def _without_arrays(value: Any, arrays: list[np.ndarray]) -> Any:
    if isinstance(value, np.ndarray):
        code = "f4" if value.dtype.kind == "f" else value.dtype.str[1:]
        arrays.append(value.astype(_CODES[code], copy=False))
        return {"array": len(arrays) - 1}
    if isinstance(value, dict):
        return {key: _without_arrays(item, arrays) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_without_arrays(item, arrays) for item in value]
    return value


def describe_track(track: Track) -> dict[str, Any]:
    """A map for the page, with its picture."""
    image = io.BytesIO()
    Image.fromarray(np.where(track.free[::-1], 255, 0).astype(np.uint8)).save(image, "PNG")
    line = track.centerline
    return {
        "type": "track",
        "name": track.name,
        "resolution": track.resolution,
        "origin": list(track.origin),
        "height": track.free.shape[0],
        "width": track.free.shape[1],
        "image": np.frombuffer(image.getvalue(), dtype=np.uint8),
        "start_line": [list(end) for end in track.start_line] if track.start_line else None,
        "centerline": None if line is None else line[:, :2].astype(np.float32).ravel(),
    }


def describe_color(color: str | Scale) -> str | dict[str, Any]:
    if isinstance(color, str):
        return color
    return vars(color) | {"values": np.asarray(color.values, dtype=np.float32)}


def _padded(size: int) -> int:
    return (size + 3) & ~3
