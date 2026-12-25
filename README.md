# reason-mcp

Control **Reason 13/14** (Reason Studios) from Claude or any other MCP client.

> This is a fork of [igBerroteran/reason-MCP](https://github.com/igBerroteran/reason-MCP) that ports it to macOS and
> Reason 14, and adds the missing Thor mapping. Status: confirmed live on macOS with
> Reason 14.2 (connection, track selection, tempo, mixer, recording a quantized Kong part); not yet retested on Windows.

reason-mcp has two parts that talk to each other. One is an MCP server written in Python. The other is a custom
**Remote** control-surface codec that runs inside Reason. Remote is the official API that hardware controllers
(Mackie Control, Launchkey, …) use, so the codec never patches or injects anything into Reason.

```
Claude ──MCP (stdio)──> reason_mcp (Python)
                           │ SysEx  F0 7D 43 4D …          ▲ item state: remotable name,
                           ▼ (virtual MIDI ports)          │ value, text shown by Reason
                    Reason ───── Lua codec "Claude MCP" ───┘
                                 + remote maps (143 scopes)
```

The codec reports what is mapped right now: the parameter name, its value and the text Reason shows. So the agent
always knows which controls exist for the selected device, and can drive them in a closed loop. For example, it
can set "Filter Freq" to exactly 600 Hz or "Tempo" to 140 BPM.

## What it can do

| Tool | What it does |
|---|---|
| `reason_status` | Connection, selected track/device, tempo, position, play/loop/click |
| `list_controls`, `get_control` | Parameters available **now** (the main surface follows the selected track's device) |
| `set_control` | Set by normalized `value` 0..1, or by `number` as displayed (Hz, ms, dB, %, BPM), using a closed-loop search |
| `set_controls` | Several parameters in one call; reports errors per control |
| `press_control`, `nudge_control` | Buttons and delta (jog) controls |
| `transport` | play, stop, record, loop, click, undo, redo, tap tempo, all notes off, … |
| `set_tempo`, `locate`, `set_loop` | Exact tempo (incl. decimals), go to bar, loop locators |
| `select_track`, `track` | Next/previous track or by name; mute/solo/monitor/next patch |
| `mixer_overview`, `mixer_set`, `mixer_bank` | Main mixer (banks of 8 channels from the Remote Base Channel) |
| `play_notes` | Play notes into the selected track |
| `record_notes` | Record notes and/or parameter automation into a track, locked to Reason's own song position |
| `check_clock` | Check that Reason really runs at the song tempo |
| `create_device`, `track_for_selected_device` | Add a device; give an insert effect its own track so its parameters can be controlled (macOS) |
| `import_audio`, `export_audio`, `export_midi`, `save_song` | Files in and out (macOS) |
| `delete_clips`, `delete_track` | Delete, then check the saved song and undo if anything else is gone (macOS) |
| `menu_command` | Any other command in Reason's menus, by name (macOS) |
| `song_info` | Tracks, clips, tempo, loop and insert effects read from a saved `.reason` file |
| `measure_audio`, `check_grid` | Levels, energy per band, clipping, loop clicks and timing of exported audio |
| `catalog` | Offline list of mappable parameters per device |

### Recording

`record_notes` starts four bars early and times every event by the song position Reason reports, not by the
computer's clock. In live tests, unquantized notes landed within about 0.01 beat at 134 BPM. Things to know:

* With `start_bar` below 5 there is no room for the run-up, so it happens at the end of a temporary loop that wraps
  around to `start_bar`. Your loop is restored afterwards. An existing clip on the track may be extended with empty bars.
* It adds to what the track holds, assumes 4/4, and records at most 64 beats per call.
* If `clock` in the result carries a warning, Reason is not playing at the song tempo. We saw 125 instead of 134 BPM
  with Bluetooth headphones. Check the audio device and sample rate in *Settings > Audio*.

### What Remote cannot do

Remote cannot create or delete devices, import or export files, or edit clips. On macOS these tools use Reason's own
menus, file dialogs and keyboard commands instead, never screen coordinates. They need the *Accessibility* permission
for the app that runs the MCP server, bring Reason to the front, and expect Reason's English menus. Do not type while
one is running. On Windows there is an experimental helper in `scripts/` (see below).

* **Checking without screenshots.** The menu tools return `last_action`, the command Undo would undo. `song_info` reads
  the saved file. It was checked against Reason 14.2 songs only and refuses files with an unknown layout.
* **Deleting saves the song.** `delete_clips` and `delete_track` save before and after, compare the two versions, and
  undo and save again if more than the wanted part is missing. `delete_clips` refuses tracks with several clips of the
  same kind.
* **Exports** never overwrite a file.
* Loading a patch by name and editing single notes are not supported.

## Requirements

* macOS with Reason 14, or Windows 10/11 with Reason 13 (Reason 12 probably works; untested)
* Python ≥ 3.10
* Virtual MIDI ports: the built-in IAC Driver on macOS, [loopMIDI](https://www.tobias-erichsen.de/software/loopmidi.html) on Windows (`winget install TobiasErichsen.loopMIDI`)
* An MCP client (Claude Code, Claude Desktop, …)

## Setup

### 1. Virtual MIDI ports

* **macOS:** open *Audio MIDI Setup → Window → Show MIDI Studio*, double-click *IAC Driver*, tick *Device is online*.
* **Windows:** open loopMIDI (it does not allow `>` in names).

Create four ports with exactly these names. The device prefix macOS adds (`IAC Driver …`, `Driver IAC …`) is handled.

```
Claude to Reason
Reason to Claude
Claude to Reason Mixer
Reason to Claude Mixer
```

You can use other names; see *Configuration*.

### 2. Install the package and the Remote codec

```bash
git clone https://github.com/gabrielepiccinnu/reason-MCP.git
cd reason-MCP
pip install -e .
python tools/install_remote.py      # copies codec + maps to Reason's user Remote folder
```

Restart Reason afterwards. Reason only reads codecs at start-up.

### 3. Add the control surfaces in Reason

*Preferences → MIDI → Remote keyboards and control surfaces → Add manually*

| Manufacturer | Model | In | Out |
|---|---|---|---|
| Claude | MCP | `Claude to Reason` | `Reason to Claude` |
| Claude | MCP Mixer | `Claude to Reason Mixer` | `Reason to Claude Mixer` |

* Tick **Master Keyboard** for `Claude MCP` if the agent should play/record notes.
* Under *Easy MIDI Inputs*, untick the two `Reason to Claude…` ports. They carry Reason's own output.
* *Options → Surface Locking*: lock `Claude MCP Mixer` to **Master Section**. The lock is saved in the song.

### 4. Register the MCP server

Claude Code:

```bash
claude mcp add reason --scope user -- python -m reason_mcp
```

If you installed into a virtual environment, use the full path of its `python`.

Claude Desktop (`claude_desktop_config.json`):

```json
{ "mcpServers": { "reason": { "command": "python", "args": ["-m", "reason_mcp"] } } }
```

Then ask the agent for `reason_status`.

## Configuration

Port names can be overridden with environment variables:
`REASON_MCP_OUT`, `REASON_MCP_IN`, `REASON_MCP_MIXER_OUT`, `REASON_MCP_MIXER_IN`.

## Regenerating the codec and maps

`tools/generate.py` builds the codec, the two remote maps and `src/reason_mcp/catalog.json` from your Reason
installation:

* Remotable item names per device come from Reason's bundled remote maps.
* The type of each item (button / value / delta / text) is inferred from the bundled codecs.
* The built-in Rack Extensions' `remote_implementation_chart` (Alligator, Pulveriser, The Echo) supply their parameters.

```bash
python tools/extract_strings.py "C:/Program Files/Propellerhead/Reason 13/Reason.exe" strings.txt   # optional
# macOS: python tools/extract_strings.py "/Applications/Reason 14.app/Contents/MacOS/Reason" strings.txt
python tools/generate.py --strings strings.txt      # uses the newest installed Reason; override with --reason
python tools/install_remote.py
```

The optional strings file is a list of strings extracted from the Reason binary. Item names use the
spelling Reason's own maps use most; the strings only break ties. With the file, the generator also adds Document items that no bundled map uses, such as `Document Name`
and `Send All Notes Off`. Neither the strings file nor any Reason file is part of this repository.

## Tests

```bash
pip install -e ".[test]"
python -m pytest tests
```

The tests run the real Lua codec in Lua 5.1 (via `lupa`). Missing globals and per-call limits are set up the way
Reason sets them. On top of that, a full simulation goes MCP tool → SysEx → codec → fake Remote engine → state.

## Experimental: creating devices via UI automation

Remote cannot create devices, so `scripts/ui.ps1` drives Reason's window directly with screenshots, clicks and
keystrokes. The device palette works this way: search, then **drag** the device into the sequencer. Double-clicking
does not create anything. `scripts/record_drums.py` and `scripts/record_wobble.py` are example sessions: they
record a half-time drum beat into Kong and a wobble bass (notes plus live filter automation) into Europa.

These scripts depend on screen coordinates and Reason's layout, and they take over the mouse while running. Treat
them as examples, not as a stable API.

## Notes for codec developers

What we learned while building this:

* Reason's Remote Lua is **5.1 without `pcall`** (`attempt to call global 'pcall' (a nil value)`).
* Callbacks that run too many instructions get the surface **inactivated** ("did not respond properly"). Keep
  `remote_init`, `remote_set_state` and `remote_deliver_midi` lean: no per-item `pairs` copies, and bounded work
  per call.
* `remote_deliver_midi` got a `max_bytes` budget of only **104 bytes** per call (~20 calls/s) in testing.
* Remote maps reject a remotable mapped twice in one scope, and **scope names are case-insensitive**
  ("Scope already defined" for `PX7` vs `px7`).
* Literal strings can be mapped to text items (`Map T6 "Some text"`). This is how the codec reports which device
  scope is active.
* The surface shown in *Add manually* uses the `description` of each port as its label; keep it short.

## Limitations

* The real range of a parameter is not exposed by Remote. `set_control(number=…)` searches against the displayed
  text and assumes it grows with the value.
* Third-party Rack Extensions without a bundled map have no mapped parameters.
* The 104-byte budget makes full state dumps slow: 2 to 8 s for a device, about 11 s for the mixer. Selecting a track
  includes one.
* Notes only reach the selected track when `Claude MCP` is the Master Keyboard (Reason allows one).

## Disclaimer

Not affiliated with or endorsed by Reason Studios. "Reason", "Rack Extension" and device names are trademarks of
their respective owners. This project uses only the documented Remote control-surface mechanism. It contains no
Reason code.

## License

MIT
