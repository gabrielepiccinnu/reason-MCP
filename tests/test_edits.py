import pytest

from reason_mcp import edits


def _song(*tracks):
    return {"tracks": [{"name": n, "clips": [{"kind": k} for k in kinds]} for n, kinds in tracks]}


SONG = _song(("Bass", ["notes"]), ("FX", []), ("Seq", ["notes", "automation"]), ("Pad", ["audio"]))


def test_clip_steps_count_lanes_from_the_bottom():
    assert edits.clip_steps(SONG, 3) == [(0, 0)]
    assert edits.clip_steps(SONG, 2) == [(1, 1), (2, 0)]
    assert edits.clip_steps(SONG, 0) == [(3, 0)]


def test_clip_steps_refuses_when_lanes_are_unclear():
    song = _song(("Bass", ["notes"]), ("Seq", ["notes", "notes"]))
    with pytest.raises(ValueError):
        edits.clip_steps(song, 0)


def test_track_name_must_be_unique():
    with pytest.raises(ValueError):
        edits._track_index(_song(("A", []), (" A", [])), "A")


def _fake(monkeypatch, after, action="Delete"):
    songs, log = [SONG, *after], []
    monkeypatch.setattr(edits, "saved", lambda path: songs.pop(0) if len(songs) > 1 else songs[0])
    for name in ("key", "menu", "focus_clips"):
        monkeypatch.setattr(edits.macos, name, lambda *a, _n=name, **k: log.append((_n, *a)))
    monkeypatch.setattr(edits.macos, "focus", lambda: "Clips")
    monkeypatch.setattr(edits.macos, "last_action", lambda: action)
    return log


def test_delete_clips_removes_automation_then_notes(monkeypatch):
    one = _song(("Bass", ["notes"]), ("FX", []), ("Seq", ["notes"]), ("Pad", ["audio"]))
    none = _song(("Bass", ["notes"]), ("FX", []), ("Seq", []), ("Pad", ["audio"]))
    log = _fake(monkeypatch, [one, none])
    assert edits.delete_clips("x", "Seq") == none
    assert ("menu", "Edit", "Undo") not in log


def test_a_wrong_deletion_is_undone(monkeypatch):
    log = _fake(monkeypatch, [_song(("Bass", []), ("FX", []), ("Seq", ["notes", "automation"]), ("Pad", ["audio"]))])
    with pytest.raises(RuntimeError, match="undone"):
        edits.delete_clips("x", "Seq")
    assert ("menu", "Edit", "Undo") in log
