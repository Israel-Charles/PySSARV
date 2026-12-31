"""Files in the MCAP format: a list of timed messages, packed in chunks.

The format is described at https://mcap.dev/spec. A file that was cut off, or that is still being
written, can be read up to its last whole chunk.
"""

from __future__ import annotations

import contextlib
import math
import os
import struct
import zlib
from collections import Counter
from collections.abc import Collection, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import BinaryIO, NamedTuple

import zstandard

MAGIC = b"\x89MCAP0\r\n"
_HEADER, _FOOTER, _SCHEMA, _CHANNEL, _MESSAGE, _CHUNK, _MESSAGE_INDEX, _CHUNK_INDEX = range(1, 9)
_STATISTICS, _METADATA, _METADATA_INDEX, _SUMMARY_OFFSET, _DATA_END = range(0x0B, 0x10)
_RECORD = struct.Struct("<BQ")
_MESSAGE_HEAD = struct.Struct("<HIQQ")
_CHUNK_HEAD = struct.Struct("<QQQI")
_PAIR = struct.Struct("<QQ")
_COMPRESSION = "zstd"
_LEVEL = 1  # half the time of the usual 3, for files that are hardly larger
_LARGEST_CHUNK = 256 * 1024 * 1024
_LARGEST_HEAD = 64 * 1024


class McapError(Exception):
    """A file cannot be read or written as MCAP."""


class Channel(NamedTuple):
    """One kind of message. `schema` describes JSON, and is empty for anything else."""

    id: int
    topic: str
    encoding: str
    type: str = ""
    schema: bytes = b""


class Chunk(NamedTuple):
    """Packed messages, ready to be written to any number of files. Times are in nanoseconds."""

    start: int
    end: int
    size: int
    crc: int
    data: bytes
    index: Mapping[int, bytes]  # time and place of each message, packed, by channel


class Message(NamedTuple):
    channel: Channel
    count: int
    time: int
    data: memoryview


class ChunkBuilder:
    """Collects messages for a chunk."""

    def __init__(self) -> None:
        self._parts: list[bytes] = []
        self._index: dict[int, bytearray] = {}
        self._start, self._end = math.inf, 0
        self._zstd = zstandard.ZstdCompressor(level=_LEVEL)
        self.size = 0

    def add(self, channel: int, count: int, time: int, data: bytes) -> None:
        head = _MESSAGE_HEAD.pack(channel, count & 0xFFFFFFFF, time, time)
        self._index.setdefault(channel, bytearray()).extend(_PAIR.pack(time, self.size))
        self._start, self._end = min(self._start, time), max(self._end, time)
        self._parts += (_RECORD.pack(_MESSAGE, len(head) + len(data)), head, data)
        self.size += _RECORD.size + len(head) + len(data)

    def finish(self) -> Chunk:
        """The chunk with all that was added. The next one begins empty."""
        data = b"".join(self._parts)
        index = {channel: bytes(pairs) for channel, pairs in self._index.items()}
        start, end = int(self._start), self._end
        self._parts, self._index, self.size = [], {}, 0
        self._start, self._end = math.inf, 0
        # A copy, since the original holds on to room for data that cannot be packed
        packed = bytes(memoryview(self._zstd.compress(data)))
        return Chunk(start, end, len(data), zlib.crc32(data), packed, index)


@dataclass
class Place:
    """Where a chunk is in a file."""

    start: int
    end: int
    offset: int
    length: int
    packed: int
    size: int
    compression: str = _COMPRESSION
    channels: dict[int, int] = field(default_factory=dict)  # where the index of each one is
    index_length: int = 0


@dataclass
class Index:
    """What is in a file, and where."""

    complete: bool = False
    data_end: int = len(MAGIC)
    channels: dict[int, Channel] = field(default_factory=dict)
    chunks: list[Place] = field(default_factory=list)
    metadata: dict[str, dict[str, str]] = field(default_factory=dict)  # the latest of each name
    metadata_at: list[tuple[int, int, str]] = field(default_factory=list)
    counts: Counter[int] = field(default_factory=Counter)  # messages, by channel


class Writer:
    """Writes a file. What is written can be read at once, also if it never gets to `close`."""

    def __init__(self, path: Path, library: str) -> None:
        self.path = path
        self.index = Index(data_end=0)
        self._file: BinaryIO = path.open("xb")
        self._put(MAGIC + _record(_HEADER, _text(""), _text(library)))

    @property
    def size(self) -> int:
        return self.index.data_end

    def add_channel(self, channel: Channel) -> None:
        if channel.id not in self.index.channels:
            self.index.channels[channel.id] = channel
            self._put(_channel(channel))

    def add_chunk(self, chunk: Chunk) -> None:
        """Write a chunk. Its channels have to be added before."""
        offset = self.index.data_end
        head = _CHUNK_HEAD.pack(chunk.start, chunk.end, chunk.size, chunk.crc)
        packed = len(chunk.data).to_bytes(8, "little")
        parts = [_record(_CHUNK, head, _text(_COMPRESSION), packed, chunk.data)]
        length = len(parts[0])
        place = Place(chunk.start, chunk.end, offset, length, len(chunk.data), chunk.size)
        at = offset + length
        for channel, pairs in chunk.index.items():
            parts.append(_record(_MESSAGE_INDEX, channel.to_bytes(2, "little"), _sized(pairs)))
            place.channels[channel] = at
            at += len(parts[-1])
            self.index.counts[channel] += len(pairs) // _PAIR.size
        place.index_length = at - offset - length
        self._put(b"".join(parts))
        self.index.chunks.append(place)

    def add_metadata(self, name: str, values: Mapping[str, str]) -> None:
        record = _metadata(name, values)
        self.index.metadata_at.append((self.index.data_end, len(record), name))
        self.index.metadata[name] = dict(values)
        self._put(record)

    def sync(self) -> None:
        """Make sure that a power cut does not lose what was written.

        The file counts as changed now, also if nothing was added, so that others leave it alone.
        """
        self._file.flush()
        os.fsync(self._file.fileno())
        with contextlib.suppress(OSError):
            os.utime(self.path)

    def close(self) -> None:
        try:
            self._file.write(_tail(self.index))
            self.sync()
        finally:
            self._file.close()

    def abandon(self) -> None:
        """Close the file as it is, after it could not be written."""
        with contextlib.suppress(OSError):
            self._file.close()

    def _put(self, data: bytes) -> None:
        self._file.write(data)
        self.index.data_end += len(data)


def amend(path: Path, name: str, values: Mapping[str, str]) -> None:
    """Replace the metadata of this name, and give the file an end if it has none."""
    with path.open("r+b") as file:
        index = read_index(file)
        record = _metadata(name, values)
        index.metadata_at.append((index.data_end, len(record), name))
        file.seek(index.data_end)
        file.truncate()
        index.data_end += len(record)
        file.write(record + _tail(index))
        file.flush()
        os.fsync(file.fileno())


def read_index(file: BinaryIO) -> Index:
    """What is in a file. Without its end, every chunk is looked for."""
    try:
        length = file.seek(0, os.SEEK_END)
        file.seek(0)
        if file.read(len(MAGIC)) != MAGIC:
            raise McapError("this is not an MCAP file")
        return _index_at_end(file, length) or _index_of_all(file, length)
    except (struct.error, ValueError, LookupError, OverflowError) as error:
        raise McapError(f"the file is damaged ({error})") from None


def read_chunk(
    file: BinaryIO,
    place: Place,
    channels: Mapping[int, Channel],
    wanted: Collection[int] | None = None,
) -> Iterator[Message]:
    """The messages of a chunk, in the order in which they were added. Or only of some channels."""
    try:
        yield from _messages(_unpacked(file, place), channels, wanted)
    except (struct.error, ValueError, LookupError, zstandard.ZstdError) as error:
        raise McapError(f"a part of the file is damaged ({error})") from None


def read_times(file: BinaryIO, place: Place, channel: int) -> list[int]:
    """When the messages of one channel in a chunk were sent, without unpacking them."""
    try:
        file.seek(place.channels[channel])
        kind, length = _RECORD.unpack(file.read(_RECORD.size))
        if kind != _MESSAGE_INDEX or length > _LARGEST_CHUNK:
            raise ValueError("an index is not where it should be")
        pairs = _Fields(file.read(length)[2:]).sized()
        return [time for time, _ in _PAIR.iter_unpack(pairs)]
    except (struct.error, ValueError, LookupError) as error:
        raise McapError(f"a part of the file is damaged ({error})") from None


def _messages(
    data: bytes, channels: Mapping[int, Channel], wanted: Collection[int] | None = None
) -> Iterator[Message]:
    view, at, end = memoryview(data), 0, len(data)
    while at < end:
        kind, length = _RECORD.unpack_from(data, at)
        at += _RECORD.size
        if at + length > end:
            raise ValueError("a message is cut off")
        if kind == _MESSAGE:
            channel, count, time, _ = _MESSAGE_HEAD.unpack_from(data, at)
            if wanted is None or channel in wanted:
                yield Message(
                    channels[channel], count, time, view[at + _MESSAGE_HEAD.size : at + length]
                )
        at += length


def _unpacked(file: BinaryIO, place: Place) -> bytes:
    if place.size > _LARGEST_CHUNK or place.packed > _LARGEST_CHUNK:
        raise ValueError("a chunk is too large")
    file.seek(place.offset + place.length - place.packed)
    packed = file.read(place.packed)
    file.seek(place.offset + _RECORD.size)
    *_, size, crc = _CHUNK_HEAD.unpack(file.read(_CHUNK_HEAD.size))
    if place.compression == _COMPRESSION:
        if zstandard.frame_content_size(packed) not in (size, -1) or size > _LARGEST_CHUNK:
            raise ValueError("a chunk has another size than it says")
        data = zstandard.ZstdDecompressor().decompress(packed, max_output_size=size)
    elif place.compression == "":
        data = packed
    else:
        raise ValueError(f"packed with {place.compression}, which is not known here")
    if len(data) != size or (crc and zlib.crc32(data) != crc):
        raise ValueError("its checksum is wrong")
    return data


def _index_at_end(file: BinaryIO, length: int) -> Index | None:
    """From the summary, or None if there is none."""
    end = _RECORD.size + 20 + len(MAGIC)
    if length < len(MAGIC) + end:
        return None
    file.seek(length - end)
    tail = file.read(end)
    if tail[-len(MAGIC) :] != MAGIC or tail[0] != _FOOTER:
        return None
    summary, _, _ = struct.unpack_from("<QQI", tail, _RECORD.size)
    data_end = summary - _RECORD.size - 4
    if not len(MAGIC) <= data_end < length:
        return None
    index = Index(complete=True, data_end=data_end)
    file.seek(summary)
    _read_all(file.read(length - end - summary), index)
    for offset, size, name in index.metadata_at:
        if size > _LARGEST_HEAD * 16:
            raise ValueError("the metadata is too large")
        file.seek(offset + _RECORD.size)
        index.metadata[name] = _Fields(file.read(size - _RECORD.size)).metadata()[1]
    return index


def _read_all(data: bytes, index: Index) -> None:
    schemas: dict[int, tuple[str, bytes]] = {}
    at = 0
    while at + _RECORD.size <= len(data):
        kind, length = _RECORD.unpack_from(data, at)
        at += _RECORD.size
        _take(kind, _Fields(data[at : at + length]), index, schemas)
        at += length


def _take(kind: int, fields: _Fields, index: Index, schemas: dict[int, tuple[str, bytes]]) -> None:
    if kind == _SCHEMA:
        id_, name = fields.number(2), fields.text()
        fields.text()
        schemas[id_] = name, fields.sized()
    elif kind == _CHANNEL:
        id_, schema = fields.number(2), fields.number(2)
        topic, encoding = fields.text(), fields.text()
        type_, text = fields.map().get("type", ""), schemas.get(schema, ("", b""))[1]
        index.channels[id_] = Channel(id_, topic, encoding, type_, text)
    elif kind == _CHUNK_INDEX:
        start, end, offset, length = (fields.number(8) for _ in range(4))
        places = _Fields(fields.sized())
        channels = {}
        while places.left:
            channel = places.number(2)
            channels[channel] = places.number(8)
        index_length, compression = fields.number(8), fields.text()
        packed, size = fields.number(8), fields.number(8)
        index.chunks.append(
            Place(start, end, offset, length, packed, size, compression, channels, index_length)
        )
    elif kind == _STATISTICS:
        fields.skip(8 + 2 + 4 + 4 + 4 + 4 + 8 + 8)
        counts = _Fields(fields.sized())
        while counts.left:
            channel = counts.number(2)
            index.counts[channel] = counts.number(8)
    elif kind == _METADATA_INDEX:
        index.metadata_at.append((fields.number(8), fields.number(8), fields.text()))


def _index_of_all(file: BinaryIO, length: int) -> Index:
    """From going through the file, without reading the messages."""
    index, schemas = Index(), {}
    at = len(MAGIC)
    last: Place | None = None
    counts: Counter[int] = Counter()  # of the last chunk
    while at + _RECORD.size <= length:
        file.seek(at)
        kind, size = _RECORD.unpack(file.read(_RECORD.size))
        if at + _RECORD.size + size > length or kind in (_DATA_END, _FOOTER) or kind == 0:
            break
        if kind == _CHUNK:
            fields = _Fields(file.read(min(size, 256)))
            start, end, unpacked = (fields.number(8) for _ in range(3))
            fields.skip(4)
            compression, packed = fields.text(), fields.number(8)
            last = Place(start, end, at, _RECORD.size + size, packed, unpacked, compression)
            index.chunks.append(last)
            counts.clear()
        elif size > _LARGEST_CHUNK:
            raise ValueError("a part is too large")
        else:
            fields = _Fields(file.read(size))
            if kind == _MESSAGE_INDEX and last:
                channel = fields.number(2)
                last.channels[channel] = at
                last.index_length += _RECORD.size + size
                counts[channel] = len(fields.sized()) // _PAIR.size
                index.counts[channel] += counts[channel]
            elif kind == _METADATA:
                name, values = fields.metadata()
                index.metadata[name] = values
                index.metadata_at.append((at, _RECORD.size + size, name))
            else:
                _take(kind, fields, index, schemas)
        at += _RECORD.size + size
        index.data_end = at
    if last and not _is_whole(file, last, index):
        index.chunks.pop()
        index.counts -= counts
        index.data_end = last.offset
    return index


def _is_whole(file: BinaryIO, last: Place, index: Index) -> bool:
    """Whether everything that belongs to the last chunk was written too."""
    try:
        there = {message.channel.id for message in _messages(_unpacked(file, last), index.channels)}
    except (struct.error, ValueError, LookupError, zstandard.ZstdError):
        return False
    return there == set(last.channels)


class _Fields:
    """Reads the fields of a record, one after the other."""

    def __init__(self, data: bytes) -> None:
        self._data = data
        self._at = 0

    @property
    def left(self) -> int:
        return len(self._data) - self._at

    def skip(self, size: int) -> bytes:
        if size > self.left:
            raise ValueError("a part is cut off")
        self._at += size
        return self._data[self._at - size : self._at]

    def number(self, size: int) -> int:
        return int.from_bytes(self.skip(size), "little")

    def sized(self) -> bytes:
        return self.skip(self.number(4))

    def text(self) -> str:
        return self.sized().decode()

    def map(self) -> dict[str, str]:
        inside, values = _Fields(self.sized()), {}
        while inside.left:
            name = inside.text()
            values[name] = inside.text()
        return values

    def metadata(self) -> tuple[str, dict[str, str]]:
        return self.text(), self.map()


def _tail(index: Index) -> bytes:
    """The end of a file: where everything is."""
    data_end = _record(_DATA_END, bytes(4))
    start = index.data_end + len(data_end)
    groups: list[tuple[int, list[bytes]]] = [
        (_SCHEMA, [_schema(one) for one in index.channels.values() if one.schema]),
        (_CHANNEL, [_channel(one, alone=True) for one in index.channels.values()]),
        (_STATISTICS, [_statistics(index)]),
        (_CHUNK_INDEX, [_chunk_index(one) for one in index.chunks]),
        (_METADATA_INDEX, [_record(_METADATA_INDEX, _PAIR.pack(offset, length), _text(name))
                           for offset, length, name in index.metadata_at]),
    ]  # fmt: skip
    parts, offsets, at = [], [], start
    for kind, records in groups:
        group = b"".join(records)
        if group:
            parts.append(group)
            offsets.append(_record(_SUMMARY_OFFSET, struct.pack("<BQQ", kind, at, len(group))))
            at += len(group)
    summary = b"".join(parts + offsets)
    footer = _RECORD.pack(_FOOTER, 20) + struct.pack("<QQ", start, at)
    crc = zlib.crc32(summary + footer)
    return b"".join((data_end, summary, footer, crc.to_bytes(4, "little"), MAGIC))


def _record(kind: int, *parts: bytes) -> bytes:
    return b"".join((_RECORD.pack(kind, sum(map(len, parts))), *parts))


def _sized(data: bytes) -> bytes:
    return len(data).to_bytes(4, "little") + data


def _text(text: str) -> bytes:
    return _sized(text.encode())


def _map(values: Iterable[tuple[str, str]]) -> bytes:
    return _sized(b"".join(_text(name) + _text(value) for name, value in values))


def _schema(channel: Channel) -> bytes:
    id_ = channel.id.to_bytes(2, "little")
    return _record(_SCHEMA, id_, _text(channel.type), _text("jsonschema"), _sized(channel.schema))


def _channel(channel: Channel, alone: bool = False) -> bytes:
    """With its schema in front, unless it is to stand `alone`. Both have the same number."""
    schema = _schema(channel) if channel.schema and not alone else b""
    ids = struct.pack("<HH", channel.id, channel.id if channel.schema else 0)
    return schema + _record(
        _CHANNEL, ids, _text(channel.topic), _text(channel.encoding), _map([("type", channel.type)])
    )


def _metadata(name: str, values: Mapping[str, str]) -> bytes:
    return _record(_METADATA, _text(name), _map(values.items()))


def _chunk_index(place: Place) -> bytes:
    channels = b"".join(struct.pack("<HQ", *one) for one in place.channels.items())
    return _record(
        _CHUNK_INDEX,
        struct.pack("<QQQQ", place.start, place.end, place.offset, place.length),
        _sized(channels),
        place.index_length.to_bytes(8, "little"),
        _text(place.compression),
        _PAIR.pack(place.packed, place.size),
    )


def _statistics(index: Index) -> bytes:
    schemas = sum(bool(one.schema) for one in index.channels.values())
    start = min((one.start for one in index.chunks), default=0)
    end = max((one.end for one in index.chunks), default=0)
    counts = b"".join(struct.pack("<HQ", *one) for one in index.counts.items())
    numbers = (index.counts.total(), schemas, len(index.channels), 0, len(index.metadata_at),
               len(index.chunks), start, end)  # fmt: skip
    return _record(_STATISTICS, struct.pack("<QHIIIIQQ", *numbers), _sized(counts))
