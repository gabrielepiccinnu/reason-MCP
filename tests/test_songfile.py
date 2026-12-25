"""Songs built here from scratch, with only the parts the reader looks at."""

import hashlib
import struct

import pytest

from reason_mcp.songfile import BLOCK, read_song

BEAT = 15360


def u32(*numbers):
    return struct.pack(f">{len(numbers)}I", *numbers)


def text(string):
    return u32(len(string.encode())) + string.encode()


def chunk(name, content=b""):
    return name + u32(len(content)) + content + b"\0" * (len(content) % 2)


def group(kind, *chunks, form=b"FORM"):
    return chunk(form, kind + b"".join(chunks))


def device(number, name, kind, inside=()):
    return group(
        b"DEVI",
        chunk(b"DESC", b"\xbc\x02\x05\0\0\xff" + u32(number) + text(name) + bytes(9) + text(kind)),
        *([chunk(b"DCHL", b"\xbc\x01\0\0\0" + u32(len(inside), *inside))] if inside else []),
        group(b"PTCH", chunk(b"DESC", b"\xbc\x01\x03\0\0\xff" + text("Init") + text(kind))),
    )


def clip(start, length, *content):
    position = chunk(b"SNIC", b"\xbc\x05\0\0\0" + u32(int(start * BEAT), int(length * BEAT)) + bytes(24))
    return group(b"LCFM", chunk(b"LCAI", b"\0"), group(b"SNCT", group(b"SNIF", position, *content)))


def notes(count):
    return chunk(b"SNTE", b"\xbc\x02\0\0\0" + u32(count) + b"\0\x24\x64\x9e\0\0" * count + bytes(4))


def track(number, *lanes):
    return group(
        b"TRFM",
        chunk(b"TRDC", b"\xbc\x05\x01\0\0" + u32(0, number) + bytes(14)),
        group(b"LNCT", *(group(b"LANF", group(b"LCCT", *clips)) for clips in lanes)),
    )


def cable(to, socket, source):
    return chunk(b"CNCT", b"\xbc\x02\x01\0\0\0" + u32(to, socket, source, 0, 1))


def song(tempo=134000, loop=(0, 64), devices=(), tracks=(), cables=(), padding=0):
    transport = b"\xbc\x01\x0f\0\0" + u32(len(tracks)) + b"\0\1" + u32(723 * BEAT, 0, 0, tempo) + b"\4\4"
    transport += u32(loop[0] * BEAT) + b"\0" + u32(loop[1] * BEAT) + bytes(24)
    root = group(
        b"RS10",
        group(b"DEVL", *devices),
        group(b"CCTL", *cables),
        group(b"SQCT", chunk(b"TRDC", transport)),
        group(b"TTCT", group(b"TFFM", group(b"TFCT", *tracks))),
        form=b"CAT ",
    )
    body = b"RS1300\x1a".ljust(128, b"\0") + root
    form = group(b"X15S", chunk(b"PADD", bytes(padding)), chunk(b"BODY", body))
    return form + chunk(b"Hash", b"\xbc\1\0\0\0" + hashlib.sha256(form).digest())


def index(stream, blocks):
    entry = struct.pack(">IQQ", 1, len(stream), len(blocks)) + struct.pack(f">{len(blocks)}Q", *blocks)
    return b"\xff" * 8 + u32(1) + entry + b"\xc0\xca\xc0\x1a\xb0\xba\xfe\x77"


def container(blocks, slots):
    head = b"X15_FILE" + u32(BLOCK, 36) + b"".join(struct.pack(">QQH", *slot, 0) for slot in slots)
    return head + b"".join(block.ljust(BLOCK, b"\xfe") for block in blocks)


def saved(tmp_path, stream):
    """A file with the song in one block."""
    path = tmp_path / "song.reason"
    path.write_bytes(container([stream, index(stream, [0])], [(1, 1), (0, 0)]))
    return path


MIX = "X15 Main Mixer Mix Channel"
DEVICES = [
    device(0, "My Interface", "Reason Hardware Interface Device"),
    device(1, "Master Section", "X15 Main Mixer Master Section"),
    device(5, "LEAD", "CRM-3 Synth"),
    device(6, "", MIX, inside=[8, 9]),
    device(8, "Echo", "se.propellerheads.Echo"),
    device(9, "Crunch", "Scream 4 Distortion"),
    device(7, "Vòce", "X15 Main Mixer Disk Channel"),
]


def test_tempo_and_loop(tmp_path):
    result = read_song(saved(tmp_path, song(tempo=127500, loop=(0, 16))))
    assert result == {"tempo": 127.5, "loop": {"start": 0.0, "end": 16.0}, "tracks": [], "channels": []}


def test_loop_start_is_not_guessed(tmp_path):
    assert read_song(saved(tmp_path, song(loop=(8, 16))))["loop"] == {"start": None, "end": 16.0}


def test_tracks_and_clips(tmp_path):
    automation = chunk(b"SAUT", b"\xbc\x02\0" + bytes(40))
    audio = group(b"SASF", chunk(b"VRTG", b"\xbc\1\0\0\0"))
    tracks = [
        track(0),
        track(5, [clip(0, 80, notes(3))], [clip(1.5, 62.5, automation)]),
        track(7, [clip(4, 64, audio), clip(68, 4)]),
    ]
    result = read_song(saved(tmp_path, song(devices=DEVICES, tracks=tracks)))
    assert result["tracks"] == [
        {"name": "Transport", "device": "Hardware Interface", "clips": []},
        {
            "name": "LEAD",
            "device": "Thor",
            "clips": [
                {"kind": "notes", "start": 0.0, "length": 80.0, "notes": 3},
                {"kind": "automation", "start": 1.5, "length": 62.5},
            ],
        },
        {
            "name": "Vòce",
            "device": "Audio Track",
            "clips": [
                {"kind": "audio", "start": 4.0, "length": 64.0},
                {"kind": "other", "start": 68.0, "length": 4.0},
            ],
        },
    ]


def test_inserts_and_channel_names(tmp_path):
    # The insert is cabled to the channel too, on other sockets.
    cables = [cable(6, 0, 9), cable(6, 4, 5), cable(8, 0, 6)]
    result = read_song(saved(tmp_path, song(devices=DEVICES, cables=cables)))
    assert result["channels"] == [
        {"name": "Master Section", "inserts": []},
        {
            "name": "LEAD",
            "inserts": [
                {"name": "Echo", "device": "Echo"},
                {"name": "Crunch", "device": "Scream 4 Distortion"},
            ],
        },
        {"name": "Vòce", "inserts": []},
    ]


def test_reads_the_last_save_from_scattered_blocks(tmp_path):
    old, new = song(tempo=100000), song(tempo=140000, padding=BLOCK)
    blocks = [new[BLOCK:], old, index(old, [1]), new[:BLOCK], index(new, [3, 0])]
    path = tmp_path / "song.reason"
    path.write_bytes(container(blocks, [(8, 4), (7, 2)]))
    assert read_song(path)["tempo"] == 140
    path.write_bytes(container(blocks, [(8, 4), (9, 2)]))
    assert read_song(path)["tempo"] == 100


@pytest.mark.parametrize("content", [b"", b"RIFF\0\0\0\0WAVE", b"MThd" + bytes(100)])
def test_other_files_are_refused(tmp_path, content):
    path = tmp_path / "other.reason"
    path.write_bytes(content)
    with pytest.raises(ValueError, match="Not a Reason song"):
        read_song(path)


@pytest.mark.parametrize("size", [8, 30, 52, 5000, 52 + BLOCK, 51 + 2 * BLOCK])
def test_truncated_songs_are_refused(tmp_path, size):
    path = saved(tmp_path, song())
    path.write_bytes(path.read_bytes()[:size])
    with pytest.raises(ValueError, match="Truncated"):
        read_song(path)


def test_damaged_songs_are_refused(tmp_path):
    stream = bytearray(song())
    stream[200] ^= 1
    with pytest.raises(ValueError, match="checksum"):
        read_song(saved(tmp_path, bytes(stream)))

    path = tmp_path / "no_index.reason"
    path.write_bytes(container([song(), b""], [(1, 1), (0, 0)]))
    with pytest.raises(ValueError, match="block index"):
        read_song(path)


def test_unknown_versions_are_refused(tmp_path):
    stream = song().replace(b"\xbc\x01\x0f", b"\xbc\x01\x10")
    end = stream.rindex(b"Hash")
    stream = stream[: end + 13] + hashlib.sha256(stream[:end]).digest() + b"\0"
    with pytest.raises(ValueError, match="version"):
        read_song(saved(tmp_path, stream))


def test_track_without_device_is_refused(tmp_path):
    with pytest.raises(ValueError, match="unknown device 3"):
        read_song(saved(tmp_path, song(tracks=[track(3)])))
