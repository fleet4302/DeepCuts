# Deep Cuts — Beat Map Generator

Standalone desktop tool and batch CLI that analyzes audio tracks (`.mp3`, `.wav`, `.flac`, `.ogg`) and generates 3-lane rhythm-game beat maps as JSON for **Deep Cuts**.

Tuned for underground rap and pluggnb (Nettspend, Zayok, Lucy Bedroque style):
- Separates drums from off-grid vocals via Harmonic-Percussive Source Separation (`librosa.decompose.hpss`) and 3 frequency bands:
  - **Lane 0 (Acid Green)**: Kick & 808 sub (`25–190 Hz`), including sustained 808 **hold** notes.
  - **Lane 1 (Amber)**: Snare & Clap (`200–3500 Hz`, weighted toward percussive snap).
  - **Lane 2 (Magenta)**: Hi-Hats & High Percussion (`5500–16000 Hz`).
- Uses selective swing-preserving quantization: onsets within `±22 ms` of a beat subdivision snap cleanly; swung/off-grid hits stay where they actually land.
- Segments songs into `intro`, `verse`, `hook`, `drop`, and `outro` with normalized `intensity` scores (`0.0–1.0`).
- Generates three playable difficulties (`easy`, `normal`, `hard`) with NPS caps, per-lane spacing guards, max 2-lane chords (no chords in `easy`), and strict silence masking.

---

## Setup

> **Note:** `requirements.txt` pins `numpy<2.4` and `scipy<1.17` for broad x86-64 SSE2 CPU compatibility (NumPy 2.4+ requires SSE4.2 / `x86-64-v2`). Python 3.12 + `ffmpeg` on `PATH` are recommended.

```powershell
cd c:\Users\lbfra\DeepCuts\beatmap_generator
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

---

## Running the Desktop App

Double-click **`run_gui.bat`**, or run from PowerShell:

```powershell
.\.venv\Scripts\python.exe main.py
```

You can also pass an audio or `.json` file directly:

```powershell
.\.venv\Scripts\python.exe main.py samples\sample_track.mp3
```

### Preview & Editing Controls

- **Drag & Drop** any `.mp3`, `.wav`, `.flac`, `.ogg`, or `.json` file onto the window, then click **Generate**.
- **`Space`**: Play / Pause synced audio and scrolling 3-lane highway.
- **Hit Clicks**: Toggle synthesized per-lane clicks to verify timing by ear.
- **Timing Nudge**: Shift the entire beat map earlier (`-25..-1 ms`) or later (`+1..+25 ms`, or custom ms) across all difficulties, or **Reset Offset**.
- **Click-to-Edit on Highway**:
  - **Left-click** an existing note: Delete it.
  - **Left-click** empty lane space: Add a **tap** note.
  - **Left-click & drag upward** on empty lane space: Add a **hold** note.
  - **Right-click** an existing note: Toggle between **tap** and **hold**.
  - **`Ctrl+Z` / `Ctrl+Y`**: Undo / Redo edits.
  - **`Ctrl+S`**: Save edits back to JSON.
- **Debug View**: Displays the full-track waveform, section bands with intensity tags, detected onsets (solid = snapped, dashed = swung/un-snapped) or active chart notes, and click-to-seek. If tempo confidence drops below `0.50`, a warning banner appears.

---

## Batch-Processing a Folder of Songs (CLI)

Use `cli.py` to process a single track or an entire folder:

```powershell
# Write <song>.json next to each audio file in a folder
.\.venv\Scripts\python.exe cli.py "C:\path\to\songs_folder"

# Overwrite existing JSONs and scan subfolders
.\.venv\Scripts\python.exe cli.py "C:\path\to\songs_folder" --recursive --overwrite

# Export directly into a Godot-ready songs folder with Vorbis .ogg copies
.\.venv\Scripts\python.exe cli.py "C:\path\to\songs_folder" --output-dir ".\godot_songs" --export-ogg --overwrite
```

Every processed track logs its detected BPM, confidence score (with `[WARNING]` if `< 0.50`), section boundaries, and note counts per difficulty. Pass `--log-file analysis.log` to save the log to disk.

---

## Output JSON Format (Godot 4 Ready)

Each `<song>.json` uses flat millisecond integers so Godot 4 can read it directly without extra processing:

```json
{
  "format_version": 1,
  "title": "sample_track",
  "audio_file": "sample_track.mp3",
  "tempo": 140.0,
  "tempo_confidence": 0.84,
  "duration_ms": 141549,
  "offset_ms": 0,
  "sections": [
    { "label": "intro", "start_ms": 0, "end_ms": 11800, "intensity": 0.24 },
    { "label": "drop", "start_ms": 11800, "end_ms": 48200, "intensity": 0.91 }
  ],
  "difficulties": {
    "easy": [
      { "time_ms": 12010, "lane": 0, "type": "tap" }
    ],
    "normal": [
      { "time_ms": 12010, "lane": 0, "type": "hold", "duration_ms": 540 }
    ],
    "hard": [
      { "time_ms": 12010, "lane": 0, "type": "hold", "duration_ms": 540 }
    ]
  }
}
```

- **Lanes**: `0` = Kick/808, `1` = Snare/Clap, `2` = Hi-Hat.
- **Note types**: `"tap"` (no `duration_ms`) or `"hold"` (includes `duration_ms` in milliseconds).
- **Nudge behavior**: Nudging shifts every `time_ms` across all difficulties and records the cumulative `offset_ms`, so the game engine reads `time_ms` directly as-is.
- **Sections**: `label` is one of `intro`, `verse`, `hook`, `drop`, `outro`; `intensity` is in `[0.0, 1.0]`.

---

## Running Tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```
