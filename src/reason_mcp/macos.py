"""Things Remote cannot do, done through Reason's menus on macOS (needs the Accessibility permission).

Only named menu items and standard file dialogs are used, never screen coordinates.
"""

import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path

PRELUDE = """
on run argv
  tell application "System Events"
    set found to (every process whose name is "Reason")
    if found is {} then error "Reason is not running"
    set frontmost of item 1 of found to true
    delay 0.3
    tell process "Reason"
"""
POSTLUDE = """
    end tell
  end tell
end run
"""

CREATE = """
      set wanted to item 1 of argv
      set seen to ""
      set create_ to menu 1 of menu bar item "Create" of menu bar 1
      repeat with g from 1 to count of menu items of create_
        if (count of menus of menu item g of create_) > 0 then
          set group_ to menu 1 of menu item g of create_
          -- devices sit in the group itself (0) or in a submenu per manufacturer
          repeat with i from 0 to count of menu items of group_
            set list_ to missing value
            if i is 0 then
              set list_ to group_
            else if (count of menus of menu item i of group_) > 0 then
              set list_ to menu 1 of menu item i of group_
            end if
            if list_ is not missing value then
              set names_ to name of every menu item of list_
              repeat with k from 1 to count of names_
                set n to item k of names_
                if n is not missing value and n is not "" then
                  if (count of menus of menu item k of list_) is 0 then
                    ignoring case
                      if n starts with wanted then
                        click menu item k of list_
                        return "OK" & n
                      end if
                    end ignoring
                    set seen to seen & n & ", "
                  end if
                end if
              end repeat
            end if
          end repeat
        end if
      end repeat
      return "NO" & seen
"""

SAVE = """
      if not (enabled of menu item "Save" of menu 1 of menu bar item "File" of menu bar 1) then return "Nothing to save"
      click menu item "Save" of menu 1 of menu bar item "File" of menu bar 1
      delay 1
      if exists window "Save" then
        key code 53
        error "the song has no file yet; save it once by hand"
      end if
      return "saved"
"""

EXPORT = """
      click menu item (item 1 of argv) of menu 1 of menu bar item "File" of menu bar 1
      repeat 25 times
        delay 0.2
        if exists window "Save" then exit repeat
      end repeat
      if not (exists window "Save") then error "the export dialog did not open"
      keystroke "g" using {command down, shift down}
      delay 0.6
      keystroke (item 2 of argv)
      delay 0.4
      key code 36
      delay 0.8
      if not (frontmost and (exists window "Save")) then error "lost the export dialog"
      keystroke "a" using command down
      delay 0.2
      keystroke (item 3 of argv)
      delay 0.3
      key code 36
      if (item 4 of argv) is "" then return "ok"
      -- a second dialog with the format settings; Return presses its Export button
      repeat 25 times
        delay 0.2
        if exists window (item 4 of argv) then exit repeat
      end repeat
      if not (frontmost and (exists window (item 4 of argv))) then error "the settings dialog did not open"
      delay 0.4
      key code 36
"""

# Finds a menu item by the start of each name on the path, so "Create Track for" matches whatever is selected.
MENU = """
      set at_ to menu 1 of menu bar item (item 1 of argv) of menu bar 1
      repeat with level from 2 to count of argv
        set found_ to 0
        set names_ to name of every menu item of at_
        repeat with exact from 1 to 2
          repeat with k from 1 to count of names_
            set n to item k of names_
            if n is not missing value and n is not "" and found_ is 0 then
              if n is (item level of argv) or (exact is 2 and n starts with (item level of argv)) then set found_ to k
            end if
          end repeat
        end repeat
        if found_ is 0 then error "no menu item '" & (item level of argv) & "'"
        set entry to menu item found_ of at_
        if level < (count of argv) then set at_ to menu 1 of entry
      end repeat
      if not (enabled of entry) then error "'" & (name of entry) & "' is not available right now"
      set n to name of entry
      click entry
      return n
"""

KEY = """
      if not frontmost then error "Reason lost the focus"
      repeat (item 2 of argv as integer) times
        key code (item 1 of argv as integer)
        delay 0.12
      end repeat
"""

# Which area has the keyboard focus shows in the name of the Select All command.
FOCUS = """
      set e to menu 1 of menu bar item "Edit" of menu bar 1
      return (name of menu item 1 of menu 1 of menu item "Select and Sort" of e) as text
"""

LAST_ACTION = """
      return name of menu item 1 of menu 1 of menu bar item "Edit" of menu bar 1
"""


def run(body, *args, timeout=30):
    if sys.platform != "darwin":
        raise RuntimeError("this tool works on macOS only")
    p = subprocess.run(
        ["osascript", "-e", PRELUDE + body + POSTLUDE, *args], capture_output=True, text=True, timeout=timeout
    )
    if p.returncode:
        raise RuntimeError(p.stderr.strip() or "osascript failed")
    return p.stdout.strip()


def create_device(name):
    out = run(CREATE, name)
    if out.startswith("NO"):
        raise ValueError(f"no device starting with '{name}'. Available: {out[2:]}")
    return out[2:]


def save_song():
    return run(SAVE)


def last_action():
    """What Undo would undo, e.g. 'Create Scream 4': tells whether a command took effect."""
    label = run(LAST_ACTION)
    return label.removeprefix("Undo").strip()


def menu(*path):
    """Choose a menu command, e.g. menu("Edit", "Select and Sort", "Select All Clips")."""
    if len(path) < 2:
        raise ValueError("give the menu and at least one item")
    return run(MENU, *path)


def _export(command, path, suffix, settings="", timeout=5):
    path = Path(path).expanduser()
    if path.suffix.lower() != suffix:
        raise ValueError(f"path must end in {suffix}")
    if not path.is_absolute() or not path.parent.is_dir():
        raise ValueError("path must be absolute, in an existing folder")
    if path.exists():
        raise FileExistsError(f"{path} exists; choose another name")
    run(EXPORT, command, str(path.parent), path.name, settings)
    # Finished when the file has stopped growing.
    end, size = time.monotonic() + timeout, -1
    while time.monotonic() < end:
        time.sleep(0.5)
        now = path.stat().st_size if path.exists() else -1
        if now > 0 and now == size:
            return str(path)
        if now != size:
            size, end = now, time.monotonic() + timeout
    raise RuntimeError(f"Reason did not write {path}")


def export_midi(path):
    return _export("Export MIDI File…", path, ".mid")


def export_audio(path, loop=True):
    command = "Export Loop as Audio File…" if loop else "Export Song as Audio File…"
    return _export(command, path, ".aif", "Audio Export Settings", timeout=20)


UP, DOWN, DELETE = 126, 125, 51

# Walks through the rack with the arrow keys until the menu names the wanted device. An arrow key also
# reduces a multiple selection to one device. Devices without a track repeat the name or show none.
SELECT_IN_RACK = """
      set wanted to "Go to Track for " & (item 1 of argv)
      set last_ to ""
      repeat with arrow in {126, 125}
        set same_ to 0
        repeat (item 2 of argv as integer) times
          if not frontmost then error "Reason lost the focus"
          key code arrow
          delay 0.1
          set now_ to ""
          repeat with n in (get name of every menu item of menu 1 of menu bar item "Edit" of menu bar 1)
            if n as text starts with "Go to Track for " then set now_ to n as text
          end repeat
          considering case
            if now_ is wanted then return "found"
          end considering
          if now_ is last_ then
            set same_ to same_ + 1
          else
            set same_ to 0
          end if
          if same_ > 8 then exit repeat
          set last_ to now_
        end repeat
      end repeat
      return "not found"
"""


def select_in_rack(name, most=100):
    """Select the device whose track has this name; the rack must be showing. False if it is not there."""
    return run(SELECT_IN_RACK, name, str(most), timeout=90) == "found"


def song_window():
    """File name of the song in front."""
    return run("      return name of window 1").removesuffix(" (Rack)")


def key(code, times=1):
    run(KEY, str(code), str(times))


def focus():
    """What the Select All command would select: 'Clips', 'Tracks', 'Devices', or '' for nothing in particular."""
    return run(FOCUS).removeprefix("Select All").strip()


def import_audio(path):
    """Import a WAV or AIFF file on a new audio track named after it, at the song position."""
    path = Path(path).expanduser()
    if path.suffix.lower() not in (".wav", ".aif", ".aiff"):
        raise ValueError("path must be a .wav or .aif file")
    if not path.is_absolute() or not path.is_file():
        raise ValueError("path must be absolute, of an existing file")
    app = run('      return POSIX path of (application file of it)')
    subprocess.run(["open", "-a", app, str(path)], check=True, timeout=20)
    # Another import may already be the last action, so wait until Reason is done: a new clip has the focus.
    time.sleep(1.5)
    for _ in range(40):
        if last_action() == "Audio Import" and focus() == "Clips":
            return path.stem
        time.sleep(0.5)
    raise RuntimeError("Reason did not import the file; look for a dialog")


def focus_clips(fresh=False):
    """No key moves the focus to the clips, but importing a clip does; undo removes it again.

    fresh: do it even if they have the focus, because after a deletion no clip is selected to start from."""
    if focus() == "Clips" and not fresh:
        return
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "focus.wav"
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(44100)
            w.writeframes(bytes(44100))
        import_audio(path)
        menu("Edit", "Undo Audio Import")
        time.sleep(0.5)
    if focus() != "Clips":
        raise RuntimeError("could not move the focus to the clips")
