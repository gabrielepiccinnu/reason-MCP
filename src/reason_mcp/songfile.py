"""Read what a saved Reason 14 song contains, without Reason.

Worked out from songs saved by Reason 14, there is no public description of the format. A file is a set
of 256 KB blocks. Block lists ("indexes") say which blocks, in which order, make up each stream; saving
writes new blocks and a new index, so blocks of older saves stay in the file and must not be read.
Stream 1 is the song, a tree of IFF chunks; the others are recorded or imported audio.
"""

import hashlib
import os
import struct

from .clock import TICKS_PER_BEAT

BLOCK = 0x40000
HEADER = 52  # bytes before the first block
SONG_STREAM = 1
GROUPS = (b"FORM", b"CAT ", b"LIST")

MASTER_SECTION = "X15 Main Mixer Master Section"
MIX_CHANNEL = "X15 Main Mixer Mix Channel"
AUDIO_CHANNEL = "X15 Main Mixer Disk Channel"
CHANNEL_INPUT = 4  # socket of a mix channel its instrument is cabled to (left)

# Internal names that say little to a user. The rest is shown as it is in the file.
DEVICE_NAMES = {
    "Reason Hardware Interface Device": "Hardware Interface",
    MASTER_SECTION: "Master Section",
    MIX_CHANNEL: "Mix Channel",
    AUDIO_CHANNEL: "Audio Track",
    "Combinator Of Devices": "Combinator",
    "CRM-3 Synth": "Thor",
}


def read_song(path):
    """Return tempo, loop, tracks with their clips, and insert effects of the song saved at `path`.

    {"tempo": 134.0,
     "loop": {"start": 0.0, "end": 64.0},
     "tracks": [{"name": "SEQ", "device": "Thor",
                 "clips": [{"kind": "notes", "start": 0.0, "length": 80.0, "notes": 88}]}],
     "channels": [{"name": "SEQ", "inserts": [{"name": "Echo", "device": "The Echo"}]}]}

    Positions and lengths are in beats (quarter notes) from the start of the song, so bar 1 is 0.
    `kind` is "notes", "automation", "audio" or "other"; only notes clips have a `notes` count.
    Tracks are in sequencer order. `channels` holds the master section and every mix channel. A mix channel
    has no name of its own in the file, it gets the name of the device cabled to its input. A Combinator
    among the inserts is one entry, the devices inside it are not listed.

    Limits:
    - loop start is None unless the loop starts at bar 1: no song with another start was at hand to
      settle where it is stored.
    - The time signature and whether the loop is on are left out for the same reason.
    - tempo is the song tempo; tempo automation is not read.
    - Lanes with more than one clip and songs with track folders were not at hand either.
    - Muted notes are probably counted, and so are notes a clip holds outside its borders.

    Raises ValueError if the file is not a Reason song, is truncated or has an unknown layout.
    """
    song = _song_stream(path)
    file_form = _only(_children(song, 0, len(song)), b"X15S")
    start, end = _only(_children(song, *file_form), b"BODY")
    if song[start : start + 4] != b"RS13":
        raise ValueError("Unknown Reason song version")
    root = _only(_children(song, start + 128, end), b"RS10")  # behind a fixed header

    devices, inserts = _devices(song, root)
    sequencer = _only(_children(song, *root), b"SQCT")
    transport = _only(_children(song, *sequencer), b"TRDC")
    tempo, loop = _transport(song, transport)
    return {
        "tempo": tempo,
        "loop": loop,
        "tracks": [_track(song, span, devices) for span in _find(song, root, b"TRFM")],
        "channels": _channels(song, root, devices, inserts),
    }


# --- blocks ------------------------------------------------------------------------------------------


def _song_stream(path):
    with open(path, "rb") as file:
        size = os.fstat(file.fileno()).st_size
        head = file.read(HEADER)
        if head[:8] != b"X15_FILE":
            raise ValueError("Not a Reason song")
        if len(head) < HEADER:
            raise ValueError("Truncated Reason song: incomplete header")
        if struct.unpack_from(">II", head, 8) != (BLOCK, HEADER - 16):
            raise ValueError("Unknown Reason song layout")

        def block(number):
            offset = HEADER + number * BLOCK
            if offset + BLOCK > size:
                raise ValueError(f"Truncated Reason song: block {number} is missing")
            file.seek(offset)
            return file.read(BLOCK)

        # Two slots, used in turn: save number and the block with that save's index.
        _, number = max(struct.unpack_from(">QQ", head, at) for at in (16, 34))
        length, numbers = _stream_blocks(block(number))
        song = b"".join(block(n) for n in numbers)[:length]
    # The song is followed by its SHA-256, which also gives away a file read while Reason was saving it.
    end = 8 + int.from_bytes(song[4:8], "big")
    if song[end + 13 : end + 45] != hashlib.sha256(song[:end]).digest():
        raise ValueError("Damaged Reason song: wrong checksum")
    return song


def _stream_blocks(index):
    """Length in bytes and block numbers of the song stream."""
    try:
        (count,) = struct.unpack_from(">I", index, 8)
        at = 12
        for _ in range(count):
            stream, length, blocks = struct.unpack_from(">IQQ", index, at)
            at += 20
            if blocks > BLOCK // 8 or length > blocks * BLOCK:
                break
            numbers = struct.unpack_from(f">{blocks}Q", index, at)
            at += 8 * blocks
            if index[at : at + 4] != b"\xc0\xca\xc0\x1a":
                break
            at += 4
            if stream == SONG_STREAM:
                return length, numbers
    except struct.error:
        pass
    raise ValueError("Damaged Reason song: no song data in the block index")


# --- chunks ------------------------------------------------------------------------------------------


def _children(data, start, end):
    """Yield (name, start, end, is group) of the chunks in a span. A group's name is its type."""
    while start < end:
        if start + 8 > end:
            raise ValueError("Damaged Reason song: incomplete chunk")
        name = data[start : start + 4]
        first = start + 8
        last = first + int.from_bytes(data[start + 4 : first], "big")
        if last > end or (name in GROUPS and last < first + 4):
            raise ValueError(f"Damaged Reason song: chunk {name!r} has a wrong size")
        if name in GROUPS:
            yield data[first : first + 4], first + 4, last, True
        else:
            yield name, first, last, False
        start = last + (last - first) % 2


def _only(chunks, name):
    for found, start, end, _ in chunks:
        if found == name:
            return start, end
    raise ValueError(f"Unexpected Reason song content: no {name.decode()} chunk")


def _find(data, span, name):
    """Yield the spans of all chunks with this name at any depth, in file order."""
    for found, start, end, group in _children(data, *span):
        if found == name:
            yield start, end
        elif group:
            yield from _find(data, (start, end), name)


def _parts(data, span):
    """Spans of the chunks directly inside a span, by name."""
    return {name: (start, end) for name, start, end, _ in _children(data, *span)}


def _record(data, span, *versions):
    """Bytes of a chunk that starts with a version, which decides where its fields are."""
    record = data[slice(*span)]
    if record[:3] not in versions:
        raise ValueError(f"Unknown Reason song version: record {record[:3].hex()}")
    return record


def _u32(record, at):
    if at + 4 > len(record):
        raise ValueError("Damaged Reason song: record too short")
    return int.from_bytes(record[at : at + 4], "big")


def _text(record, at):
    """A string stored after its length, and the offset behind it."""
    end = at + 4 + _u32(record, at)
    if end > len(record):
        raise ValueError("Damaged Reason song: record too short")
    return record[at + 4 : end].decode("utf-8", "replace"), end


# --- song content ------------------------------------------------------------------------------------


def _transport(data, span):
    record = _record(data, span, b"\xbc\x01\x0f")
    end = _u32(record, 34) / TICKS_PER_BEAT
    # 5 bytes before the end hold the start and a flag, in an order the songs at hand do not tell.
    start = None if any(record[29:34]) else 0.0
    return _u32(record, 23) / 1000, {"start": start, "end": end}


def _devices(data, root):
    """Devices by id as (name, type), and the ids of the devices inside each device."""
    devices, inside = {}, {}
    for span in _find(data, root, b"DEVI"):
        parts = _parts(data, span)
        if b"DESC" not in parts or b"PTCH" not in parts:
            raise ValueError("Unexpected Reason song content: device without description")
        record = _record(data, parts[b"DESC"], b"\xbc\x02\x05", b"\xbc\x03\x04")
        device = _u32(record, 6)
        name, _ = _text(record, 10)
        patch = _record(data, _only(_children(data, *parts[b"PTCH"]), b"DESC"), b"\xbc\x01\x03")
        _, at = _text(patch, 6)
        kind, _ = _text(patch, at)
        devices[device] = name, kind
        if b"DCHL" in parts:
            record = _record(data, parts[b"DCHL"], b"\xbc\x01\x00")
            inside[device] = [_u32(record, 9 + 4 * i) for i in range(_u32(record, 5))]
    return devices, inside


def _device_name(kind):
    if kind in DEVICE_NAMES:
        return DEVICE_NAMES[kind]
    # Rack Extensions have ids such as se.propellerheads.Europa.
    return kind.rsplit(".", 1)[1] if kind.count(".") >= 2 and " " not in kind else kind


def _track(data, span, devices):
    record = _record(data, _only(_children(data, *span), b"TRDC"), b"\xbc\x05\x01")
    device = _u32(record, 9)
    if device not in devices:
        raise ValueError(f"Unexpected Reason song content: track of unknown device {device}")
    name, kind = devices[device]
    if device == 0:
        name = "Transport"  # what Reason calls it; the file has the name of the hardware interface
    return {
        "name": name,
        "device": _device_name(kind),
        "clips": [_clip(data, clip) for clip in _find(data, span, b"SNIF")],
    }


def _clip(data, span):
    parts = _parts(data, span)
    if b"SNIC" not in parts:
        raise ValueError("Unexpected Reason song content: clip without position")
    record = _record(data, parts[b"SNIC"], b"\xbc\x05\x00")
    kinds = {b"SNTE": "notes", b"SAUT": "automation", b"SASF": "audio"}
    clip = {
        "kind": next((kinds[name] for name in parts if name in kinds), "other"),
        "start": _u32(record, 5) / TICKS_PER_BEAT,
        "length": _u32(record, 9) / TICKS_PER_BEAT,
    }
    if clip["kind"] == "notes":
        clip["notes"] = _u32(_record(data, parts[b"SNTE"], b"\xbc\x02\x00"), 5)
    return clip


def _channels(data, root, devices, inserts):
    sources = {}
    for span in _find(data, root, b"CNCT"):
        record = _record(data, span, b"\xbc\x02\x01")
        to, socket, source = _u32(record, 6), _u32(record, 10), _u32(record, 14)
        if socket == CHANNEL_INPUT:
            sources[to] = source

    def entry(device):
        if device not in devices:
            raise ValueError(f"Unexpected Reason song content: unknown insert device {device}")
        name, kind = devices[device]
        return {"name": name, "device": _device_name(kind)}

    channels = []
    for device, (name, kind) in devices.items():
        if kind in (MASTER_SECTION, MIX_CHANNEL, AUDIO_CHANNEL):
            if not name and sources.get(device) in devices:
                name = devices[sources[device]][0]
            channels.append({"name": name, "inserts": [entry(d) for d in inserts.get(device, [])]})
    return channels
