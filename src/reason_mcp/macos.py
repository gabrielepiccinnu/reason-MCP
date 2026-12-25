"""Things Remote cannot do, done through Reason's menus on macOS (needs the Accessibility permission).

Only named menu items and standard file dialogs are used, never screen coordinates.
"""

import subprocess
import sys
import time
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

EXPORT_MIDI = """
      click menu item "Export MIDI File…" of menu 1 of menu bar item "File" of menu bar 1
      repeat 25 times
        delay 0.2
        if exists window "Save" then exit repeat
      end repeat
      if not (exists window "Save") then error "the export dialog did not open"
      keystroke "g" using {command down, shift down}
      delay 0.6
      keystroke (item 1 of argv)
      delay 0.4
      key code 36
      delay 0.8
      if not (frontmost and (exists window "Save")) then error "lost the export dialog"
      keystroke "a" using command down
      delay 0.2
      keystroke (item 2 of argv)
      delay 0.3
      key code 36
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


def export_midi(path):
    path = Path(path).expanduser()
    if path.suffix.lower() != ".mid":
        raise ValueError("path must end in .mid")
    if not path.is_absolute() or not path.parent.is_dir():
        raise ValueError("path must be absolute, in an existing folder")
    if path.exists():
        raise FileExistsError(f"{path} exists; choose another name")
    run(EXPORT_MIDI, str(path.parent), path.name)
    for _ in range(25):
        if path.exists() and path.stat().st_size:
            return str(path)
        time.sleep(0.2)
    raise RuntimeError(f"Reason did not write {path}")
