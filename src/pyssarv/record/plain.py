"""Turns what modules send each other, and what they remember, into plain data and back.

The data is JSON. Numbers of arrays are kept apart, as raw bytes behind it. In the JSON, `"~"`
says what an object was.

Nothing is lost, except in drawings, which no module reads. Distances in whole millimeters, as a
LiDAR reports them, take a quarter of the space, and drawings are rounded to that. Reading runs
nothing from the data: it only fills in objects of classes that PySSARV or an installed add-on
defines.
"""

from __future__ import annotations

import dataclasses
import importlib
import json
import math
import sys
from collections import deque
from collections.abc import Callable, Collection, Mapping
from typing import Any

import numpy as np

from pyssarv.core import ParamError, Params

JSON, PACKED = "json", "pyssarv"  # with arrays, or without
OURS = frozenset({"pyssarv"})  # packages whose classes are filled in
_KIND = "~"
_DEEPEST = 40
_RANDOM = ("PCG64", "PCG64DXSM", "MT19937", "Philox", "SFC64")
_encode = json.JSONEncoder(separators=(",", ":"), allow_nan=False).encode


class PlainError(Exception):
    """A value cannot be stored, or data cannot be read."""


def dump(value: Any, exact: bool = True, trusted: Collection[str] = OURS) -> tuple[str, bytes]:
    """The data for a value, and how it is written. Not `exact` rounds the numbers of arrays."""
    return _Dump(exact, trusted).whole(value)


def dump_memory(
    component: Any, inputs: Mapping[int, tuple[str, int]], trusted: Collection[str] = OURS
) -> bytes:
    """What a component remembers besides its parameters.

    `inputs` says which objects came from a topic, by their `id`, so that they are the same
    object again after `load_memory`. What cannot be stored is left out, and named.
    """
    dumped, left = _Dump(True, trusted, inputs, objects=True), []
    memory = {}
    for name, value in vars(component).items():
        if name == "params":
            continue
        room = len(dumped.arrays)
        try:
            memory[name] = dumped.plain(value)
        except PlainError:
            del dumped.arrays[room:]
            dumped.size = sum(map(len, dumped.arrays))
            left.append(name)
    return dumped.packed({"has": memory, "left": left})


def load(encoding: str, data: bytes, trusted: Collection[str] = OURS) -> Any:
    return _guarded(lambda: _Load(encoding, data, trusted).whole())


def load_memory(
    data: bytes, find: Callable[[str, int], Any], trusted: Collection[str] = OURS
) -> tuple[dict[str, Any], list[str]]:
    """The attributes to set, and the names of those that could not be stored.

    `find` gives the value of a topic, by its count.
    """

    def read() -> tuple[dict[str, Any], list[str]]:
        loading = _Load(PACKED, data, trusted, find, objects=True)
        memory = {name: loading.value(item) for name, item in loading.body["has"].items()}
        return memory, [str(name) for name in loading.body["left"]]

    return _guarded(read)


def _guarded(read: Callable[[], Any]) -> Any:
    try:
        return read()
    except PlainError:
        raise
    except (ArithmeticError, AttributeError, LookupError, TypeError, ValueError, ParamError,
            RecursionError, MemoryError) as error:  # fmt: skip
        raise PlainError(f"cannot be read ({type(error).__name__}: {error})") from None


class _Dump:
    def __init__(
        self,
        exact: bool,
        trusted: Collection[str],
        inputs: Mapping[int, tuple[str, int]] | None = None,
        objects: bool = False,
    ) -> None:
        self.arrays: list[bytes] = []
        self.size = 0
        self._exact = exact
        self._trusted = trusted
        self._inputs = inputs or {}
        self._objects = objects
        self._depth = 0

    def whole(self, value: Any) -> tuple[str, bytes]:
        body = self.plain(value)
        if self.arrays:
            return PACKED, self.packed(body)
        # Other programs expect an object.
        return JSON, _encode(body if isinstance(body, dict) else {"value": body}).encode()

    def packed(self, body: Any) -> bytes:
        text = _encode(body).encode()
        return b"".join((len(text).to_bytes(4, "little"), text, *self.arrays))

    def plain(self, value: Any) -> Any:
        kind = type(value)
        if kind is float:
            return value if math.isfinite(value) else {_KIND: "float", "is": repr(value)}
        if value is None or kind is bool or kind is int or kind is str:
            return value
        if self._depth > _DEEPEST:
            raise PlainError("too deep, or it contains itself")
        self._depth += 1
        try:
            return self._object(value, kind)
        finally:
            self._depth -= 1

    def _object(self, value: Any, kind: type) -> Any:
        if self._inputs and id(value) in self._inputs:
            topic, count = self._inputs[id(value)]
            return {_KIND: "input", "topic": topic, "count": count}
        if kind is tuple:
            return [self.plain(item) for item in value]
        if kind is np.ndarray:
            return self._array(value)
        names = _names(kind)
        if names is not None:
            self._check(kind)
            plain = self.plain
            described = {name: plain(getattr(value, name)) for name in names}
            return {_KIND: _title(kind), **described}
        if kind is np.float64:
            return self.plain(float(value))
        if isinstance(value, np.generic):
            if value.dtype.kind not in "fiub":
                raise PlainError(f"{kind.__name__} cannot be stored")
            return {_KIND: "number", "type": value.dtype.str, "is": self.plain(value.item())}
        if kind in (list, set, frozenset):
            return {_KIND: kind.__name__, "of": [self.plain(item) for item in value]}
        if kind is deque:
            items = [self.plain(item) for item in value]
            return {_KIND: "deque", "of": items, "most": value.maxlen}
        if kind is dict:
            pairs = [[self.plain(key), self.plain(item)] for key, item in value.items()]
            return {_KIND: "dict", "of": pairs}
        if kind is np.random.Generator:
            state = value.bit_generator.state
            if state.get("bit_generator") not in _RANDOM:
                raise PlainError("this kind of random numbers cannot be stored")
            return {_KIND: "random", "state": self.plain(state)}
        if self._objects and _is_simple(kind):
            self._check(kind)
            has = {name: self.plain(item) for name, item in vars(value).items()}
            return {_KIND: _title(kind), **has}
        raise PlainError(f"{kind.__name__} cannot be stored")

    def _check(self, kind: type) -> None:
        if kind.__module__.partition(".")[0] not in self._trusted or "." in kind.__qualname__:
            raise PlainError(f"{_title(kind)} cannot be stored")

    def _array(self, array: np.ndarray) -> dict[str, Any]:
        kind = array.dtype.kind
        if kind == "b":
            data, type_ = np.packbits(array), "bits"
        elif kind == "f" and array.dtype.itemsize == 8:
            data, type_ = _millimeters(array) if self._exact else _rounded(array)
        elif kind in "fiu":
            type_ = array.dtype.newbyteorder("<").str
            data = array.astype(type_, copy=False)
        else:
            raise PlainError(f"an array of {array.dtype} cannot be stored")
        raw = data.tobytes()
        self.arrays.append(raw)
        self.size += len(raw)
        at = self.size - len(raw)
        return {_KIND: "array", "type": type_, "shape": list(array.shape), "at": at}


class _Load:
    def __init__(
        self,
        encoding: str,
        data: bytes,
        trusted: Collection[str],
        find: Callable[[str, int], Any] | None = None,
        objects: bool = False,
    ) -> None:
        self._data = memoryview(data)
        self._start = 0
        self._trusted = trusted
        self._find = find
        self._objects = objects
        if encoding == JSON:
            self.body = json.loads(data)
        elif encoding == PACKED:
            length = int.from_bytes(self._data[:4], "little")
            self._start = 4 + length
            self.body = json.loads(bytes(self._data[4 : self._start]))
        else:
            raise PlainError(f"unknown encoding '{encoding}'")

    def whole(self) -> Any:
        body = self.body
        return self.value(body["value"] if list(body) == ["value"] else body)

    def value(self, item: Any) -> Any:
        kind = type(item)
        if kind is list:
            return tuple([self.value(one) for one in item])
        if kind is not dict:
            return item
        kind = item[_KIND]
        if ":" in kind:
            return self._instance(kind, item)
        if kind == "array":
            return self._array(item)
        if kind == "float":
            return {"inf": math.inf, "-inf": -math.inf, "nan": math.nan}[item["is"]]
        if kind == "number":
            type_ = np.dtype(item["type"])
            if type_.kind not in "fiub":
                raise PlainError(f"a number of {type_} cannot be read")
            return type_.type(self.value(item["is"]))
        if kind == "input" and self._find:
            return self._find(str(item["topic"]), int(item["count"]))
        if kind == "random":
            state = self.value(item["state"])
            if state["bit_generator"] not in _RANDOM:
                raise PlainError("unknown random numbers")
            bits = getattr(np.random, state["bit_generator"])()
            bits.state = state
            return np.random.Generator(bits)
        items = [self.value(one) for one in item["of"]]
        if kind == "dict":
            return dict(items)
        if kind == "deque":
            return deque(items, item["most"])
        return {"list": list, "set": set, "frozenset": frozenset}[kind](items)

    def _instance(self, title: str, item: dict[str, Any]) -> Any:
        kind = find_class(title, self._trusted)
        has = {name: self.value(one) for name, one in item.items() if name != _KIND}
        if issubclass(kind, Params):
            return kind.checked({name: has[name] for name in has if name in kind.model_fields})
        names = _names(kind)
        if names is None:
            if not self._objects or not _is_simple(kind):
                raise PlainError(f"{title} is not for storing")
            made = object.__new__(kind)
            made.__dict__.update(has)
            return made
        if issubclass(kind, tuple):
            return kind(**{name: has[name] for name in names if name in has})
        made = object.__new__(kind)
        for field in dataclasses.fields(kind):
            if field.name in has:
                value = has[field.name]
            elif field.default is not dataclasses.MISSING:
                value = field.default
            elif field.default_factory is not dataclasses.MISSING:
                value = field.default_factory()
            else:
                raise PlainError(f"{title} without {field.name}")
            object.__setattr__(made, field.name, value)
        return made

    def _array(self, item: dict[str, Any]) -> np.ndarray:
        shape, at, type_ = tuple(map(int, item["shape"])), int(item["at"]), item["type"]
        size = math.prod(shape)
        if at < 0 or any(length < 0 for length in shape):
            raise PlainError("an array with an impossible place")
        stored = np.dtype({"bits": "u1", "mm": "<u2", "mm2": "<i2"}.get(type_, type_))
        if stored.kind not in "fiu":
            raise PlainError(f"an array of {stored} cannot be read")
        count = (size + 7) // 8 if type_ == "bits" else size
        flat = np.frombuffer(self._data, stored, count, self._start + at) if count else np.empty(
            0, stored)  # fmt: skip
        if type_ == "bits":
            array = np.unpackbits(flat, count=size).astype(bool)
        else:
            array = flat / 1000 if type_ in ("mm", "mm2") else flat.copy()
        array = array.reshape(shape)
        if not self._objects:  # what comes from a topic is shared, and nobody changes it
            array.setflags(write=False)
        return array


def _millimeters(array: np.ndarray) -> tuple[np.ndarray, str]:
    """The same distances in whole millimeters, unless that would lose something."""
    exact = array.astype("<f8", copy=False), "<f8"
    if not array.size:
        return exact
    for some in (array.ravel()[:4], array):  # most other arrays are ruled out by the first few
        whole = np.rint(some * 1000)
        if not (whole.min() >= 0 and whole.max() < 65536) or np.signbit(some).any():
            return exact
        if not np.array_equal(whole / 1000, some):
            return exact
    return whole.astype("<u2"), "mm"


def _rounded(array: np.ndarray) -> tuple[np.ndarray, str]:
    """To a millimeter if these can be places on a map, and to 7 digits otherwise."""
    if array.size:
        low, high = array.min(), array.max()
        if high - low > 0.5 and low > -32 and high < 32:
            return np.rint(array * 1000).astype("<i2"), "mm2"
    return array.astype("<f4"), "<f4"


_known: dict[type, tuple[str, ...] | None] = {}


def _names(kind: type) -> tuple[str, ...] | None:
    """The fields of a message, or None if this is something else."""
    if kind not in _known:
        names = None
        if dataclasses.is_dataclass(kind):
            names = tuple(field.name for field in dataclasses.fields(kind))
        elif issubclass(kind, tuple) and hasattr(kind, "_fields"):
            names = tuple(kind._fields)
        elif issubclass(kind, Params):
            names = tuple(kind.model_fields)
        _known[kind] = names
    return _known[kind]


def _is_simple(kind: type) -> bool:
    """Whether an object is nothing more than its attributes."""
    return (
        type(kind) is type
        and kind.__mro__[-2:] == (kind, object)
        and kind.__dictoffset__ != 0
        and not hasattr(kind, "__del__")
    )


def _title(kind: type) -> str:
    return f"{kind.__module__}:{kind.__qualname__}"


def find_class(title: str, trusted: Collection[str]) -> type:
    where, _, name = title.partition(":")
    if where.partition(".")[0] not in trusted or where.endswith("__main__"):
        raise PlainError(f"{title} is not known here")
    module = sys.modules.get(where)
    if module is None and where.partition(".")[0] in OURS:
        try:
            module = importlib.import_module(where)
        except ImportError:
            module = None
    kind = vars(module).get(name) if module else None
    if not isinstance(kind, type) or _title(kind) != title:
        raise PlainError(f"{title} is not known here")
    return kind
