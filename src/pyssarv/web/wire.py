"""Messages to the page: JSON with the arrays kept apart, as raw bytes."""

from __future__ import annotations

import json
from typing import Any

import numpy as np

_CODES = {"f": np.dtype("<f4"), "u": np.dtype("u1")}


def pack(message: dict[str, Any]) -> bytes:
    """One binary message.

    It holds the length of the JSON, the JSON, then the arrays, each starting at a multiple of 4.
    In the JSON, `{"array": i}` stands for array `i`, and `arrays` lists where each one is.
    """
    arrays: list[np.ndarray] = []
    body = _without_arrays(message, arrays)
    places, offset = [], 0
    for array in arrays:
        places.append([offset, array.size, "f4" if array.dtype.kind == "f" else "u1"])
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
        arrays.append(value.astype(_CODES[value.dtype.kind], copy=False))
        return {"array": len(arrays) - 1}
    if isinstance(value, dict):
        return {key: _without_arrays(item, arrays) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_without_arrays(item, arrays) for item in value]
    return value


def _padded(size: int) -> int:
    return (size + 3) & ~3
