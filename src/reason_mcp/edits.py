"""Delete tracks and clips by keyboard, checked against the saved song.

Reason shows neither the selection nor the clips to other programs. So the song is saved and read before
and after; if anything but the wanted part is gone, the deletion is undone and the song saved again.
"""

import time
from pathlib import Path

from . import macos
from .songfile import read_song

SAVE_TIMEOUT = 20


def saved(path):
    """Save the open song, which must be the one at `path`, and read it."""
    path = Path(path).expanduser()
    if macos.song_window() != path.name:
        raise ValueError(f"{path.name} is not the song in front in Reason")
    before = path.stat().st_mtime_ns
    if macos.save_song() != "Nothing to save":
        end = time.monotonic() + SAVE_TIMEOUT
        while path.stat().st_mtime_ns == before:
            if time.monotonic() > end:
                raise RuntimeError("Reason did not save the song")
            time.sleep(0.2)
    for _ in range(20):
        try:
            return read_song(path)
        except ValueError:  # still being written
            time.sleep(0.3)
    return read_song(path)


def _content(song):
    return [(t["name"], t["clips"]) for t in song["tracks"]]


def _track_index(song, name):
    names = [t["name"].strip() for t in song["tracks"]]
    if names.count(name.strip()) != 1:
        raise ValueError(f"need exactly one track named '{name}'. Tracks: {names}")
    return names.index(name.strip())


def _check(path, wanted, action):
    if macos.last_action() != action:
        raise RuntimeError(f"nothing was deleted; the last action is '{macos.last_action()}'")
    song = saved(path)
    if _content(song) != wanted:
        macos.menu("Edit", "Undo")
        saved(path)
        raise RuntimeError("something else was deleted, so it was undone; the song is as before")
    return song


def clip_steps(song, index):
    """[(steps up from the lowest lane, clip number)] for the clips of a track, lowest lane first."""
    lanes = []
    for i, track in enumerate(song["tracks"][index:], index):
        kinds = [c["kind"] for c in track["clips"]]
        if len(set(kinds)) != len(kinds):
            # The file does not tell whether these share a lane, so the number of key presses is unknown.
            raise ValueError(f"track '{track['name']}' has several {kinds[0]} clips; delete by hand")
        lanes += [(i, n) for n in range(len(kinds))]
    return [(steps, n) for steps, (i, n) in enumerate(reversed(lanes)) if i == index]


def delete_clips(path, track):
    song = saved(path)
    index = _track_index(song, track)
    count = len(song["tracks"][index]["clips"])
    if not count:
        return song
    for _ in range(count):
        steps, number = clip_steps(song, index)[0]
        wanted = _content(song)
        wanted[index] = (wanted[index][0], [c for n, c in enumerate(wanted[index][1]) if n != number])
        macos.focus_clips(fresh=True)
        macos.key(macos.DOWN, sum(len(t["clips"]) for t in song["tracks"]) + 1)
        if steps:
            macos.key(macos.UP, steps)
        if macos.focus() != "Clips":
            raise RuntimeError("lost the focus on the clips; nothing was deleted")
        macos.key(macos.DELETE)
        song = _check(path, wanted, "Delete")
    return song


def delete_track(path, track):
    song = saved(path)
    index = _track_index(song, track)
    if song["tracks"][index]["name"] in ("Transport", "Master Section"):
        raise ValueError("this track cannot be deleted")
    wanted = _content(song)
    del wanted[index]
    macos.menu("View", "Show Rack")
    time.sleep(0.8)
    try:
        if not macos.select_in_rack(song["tracks"][index]["name"]):
            raise RuntimeError(f"did not find '{track}' in the rack; nothing was deleted")
        macos.menu("Edit", "Delete Devices and Tracks")
        time.sleep(0.5)
    finally:
        macos.menu("View", "Show Sequencer Only")
    return _check(path, wanted, "Delete Devices and Tracks")

