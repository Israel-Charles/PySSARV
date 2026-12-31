"""The file format of recordings."""

import random

import pytest

from pyssarv.record.mcap import (
    Channel,
    ChunkBuilder,
    McapError,
    Writer,
    amend,
    read_chunk,
    read_index,
    read_times,
)

CHANNELS = (
    Channel(1, "speed", "json", "Speed", b'{"type": "object"}'),
    Channel(2, "scan", "pyssarv", "Scan"),
)
CHUNKS, PER_CHUNK = 5, 60


@pytest.fixture
def written(tmp_path):
    """A file, and the messages in it."""
    path, sent = tmp_path / "run.mcap", []
    writer, builder, chance = Writer(path, "test"), ChunkBuilder(), random.Random(1)
    for channel in CHANNELS:
        writer.add_channel(channel)
    writer.add_metadata("run", {"name": "first"})
    for i in range(CHUNKS * PER_CHUNK // 2):
        for channel in CHANNELS:
            data = b'{"value":%d}' % i if channel.id == 1 else chance.randbytes(20)
            sent.append((channel.topic, i, i * 10**7, data))
            builder.add(channel.id, *sent[-1][1:])
        if (i + 1) % (PER_CHUNK // 2) == 0:
            writer.add_chunk(builder.finish())
    writer.close()
    return path, sent


def read(path):
    with path.open("rb") as file:
        index = read_index(file)
        messages = [
            (one.channel.topic, one.count, one.time, bytes(one.data))
            for place in index.chunks
            for one in read_chunk(file, place, index.channels)
        ]
    return index, messages


def read_with_the_official_package(path):
    reader = pytest.importorskip("mcap.reader")
    found = []
    for kind in (reader.SeekingReader, reader.NonSeekingReader):
        with path.open("rb") as file:
            messages = kind(file, validate_crcs=True).iter_messages(log_time_order=False)
            found.append([(channel.topic, message.sequence, message.log_time, message.data)
                          for _, channel, message in messages])  # fmt: skip
    with path.open("rb") as file:
        seeking = reader.make_reader(file, validate_crcs=True)
        statistics = seeking.get_summary().statistics
        metadata = [one.metadata for one in seeking.iter_metadata()]
    assert found[0] == found[1]
    assert statistics.message_count == len(found[0])
    return found[0], metadata


def test_messages_come_back(written):
    path, sent = written
    index, messages = read(path)
    assert index.complete
    assert messages == sent
    assert index.channels == {one.id: one for one in CHANNELS}
    assert index.metadata == {"run": {"name": "first"}}
    assert index.counts == {1: len(sent) // 2, 2: len(sent) // 2}
    with path.open("rb") as file:
        assert read_times(file, index.chunks[1], 1)[0] == PER_CHUNK // 2 * 10**7


def test_other_programs_can_read_it(written):
    path, sent = written
    assert read_with_the_official_package(path) == (sent, [{"name": "first"}])
    amend(path, "run", {"name": "second", "note": "schön"})
    messages, metadata = read_with_the_official_package(path)
    assert messages == sent
    assert metadata[-1] == {"name": "second", "note": "schön"}


def test_cut_off_anywhere_it_can_be_read_up_to_there(written):
    path, sent = written
    whole, most = path.read_bytes(), 0
    for length in [*range(8, len(whole), 53), len(whole) - 1]:
        path.write_bytes(whole[:length])
        index, messages = read(path)
        assert messages == sent[: len(messages)]
        assert len(messages) % PER_CHUNK == 0
        assert index.counts.total() == len(messages) >= most
        most = len(messages)
    assert most == len(sent)


def test_a_file_without_an_end_gets_one(written):
    path, sent = written
    path.write_bytes(path.read_bytes()[: path.stat().st_size // 2])
    assert not read(path)[0].complete
    amend(path, "run", {"name": "repaired"})
    index, messages = read(path)
    assert index.complete
    assert index.metadata["run"] == {"name": "repaired"}
    assert 0 < len(messages) < len(sent)
    assert messages == sent[: len(messages)]


def test_damage_is_noticed(written):
    path, sent = written
    whole, chance, refused = path.read_bytes(), random.Random(2), 0
    for _ in range(400):
        damaged = bytearray(whole)
        for _ in range(chance.randint(1, 4)):
            damaged[chance.randrange(len(damaged))] = chance.randrange(256)
        path.write_bytes(damaged)
        try:
            _, messages = read(path)
        except McapError:
            refused += 1
        else:
            assert all(one[3] in {data for *_, data in sent} for one in messages)
    assert refused > 100


@pytest.mark.parametrize(
    "content", [b"", b"\x89MCAP0\r\n"[:5], b"PK\x03\x04 a zip file", b"\0" * 99]
)
def test_another_file_is_refused(tmp_path, content):
    path = tmp_path / "other.mcap"
    path.write_bytes(content)
    with pytest.raises(McapError):
        read(path)


def test_a_file_is_never_replaced(written):
    with pytest.raises(FileExistsError):
        Writer(written[0], "test")
