# Deep Cuts

**Deep Cuts** is a portrait Android rhythm fishing roguelike prototype built in **Godot 4 (GDScript)**, paired with a standalone Python beat map generator tuned for underground rap and pluggnb tracks (loose swung drums, heavy sustained 808s, sparse hi-hats, and off-grid vocals).

---

## Repository Structure

```text
DeepCuts/
├── godot_game/           # Godot 4 portrait Android rhythm core prototype
├── beatmap_generator/    # Standalone Python audio-to-beatmap tool + preview editor
└── push_to_github.bat    # One-click GitHub repo creation & push script
```

---

## Part 1: Godot 4 Rhythm Core Prototype (`godot_game/`)

A portrait (`1080x1920`) Android rhythm prototype that loads tracks dynamically from `user://songs` (an `.ogg` or `.mp3` paired with a same-name beat map `.json`).

### Features
- **3-Lane Perspective Highway**: Multitouch lane zones across the screen width, tap and hold notes, per-lane hit flashes, combo counter, and `PERFECT` (`<= 45 ms`) / `GOOD` (`<= 100 ms`) / `MISS` judgments.
- **Hardware-Audio Timing**: Driven by `AudioStreamPlayer.get_playback_position() + AudioServer.get_time_since_last_mix() - AudioServer.get_output_latency()` (never frame delta).
- **Audio Calibration**: Built-in 120 BPM click calibration screen averaging 16 taps (with outlier trimming and manual `±5 ms` fine-tuning) saved to `user://settings.cfg`.
- **Debug Overlay**: Toggleable live readout of `Audio Time`, `Output Latency`, `Offset`, and `Last Hit Error (ms)`.
- **Bundled Sample Track**: Ships with `sample_track` pre-seeded into `user://songs` on first launch.

See [`godot_game/README.md`](godot_game/README.md) for song placement on Android, timing window configuration (`scripts/config.gd`), and APK export instructions.

---

## Part 2: Beat Map Generator (`beatmap_generator/`)

A standalone Python desktop tool and batch CLI that analyzes `.mp3`, `.wav`, `.flac`, and `.ogg` files and outputs Godot-ready beat map JSONs.

### Features
- **3-Band Spectral Separation + HPSS**:
  - **Lane 0 (Kick & 808)**: `25–190 Hz` with sustained 808 hold-note detection.
  - **Lane 1 (Snare & Clap)**: `200–3500 Hz` on the percussive component to reject off-grid vocals.
  - **Lane 2 (Hi-Hats & High Percussion)**: `5500–16000 Hz` on the percussive component.
- **Swing-Preserving Quantization**: Snaps onsets within `±22 ms` of 1/4, 1/8, 1/16, or 1/12 triplet subdivisions while keeping swung hits where they actually land.
- **Section & Intensity Tagging**: Segments songs into `intro`, `verse`, `hook`, `drop`, and `outro` with normalized intensity (`0.0–1.0`).
- **Three Difficulties**: `easy`, `normal`, and `hard` with NPS caps, spacing guards, and strict silence exclusion.
- **Desktop Preview & Editor (`PySide6`)**: Drag-and-drop audio, synced 3-lane scrolling preview, synthesized per-lane Hit Clicks, global timing nudge (`ms`), click/drag note editing with undo/redo, and a debug waveform overlay.
- **Batch CLI**: `cli.py` processes single files or entire folders and supports `--export-ogg` for direct handoff to Godot's `user://songs`.

See [`beatmap_generator/README.md`](beatmap_generator/README.md) for setup, editor controls, CLI flags, and the full JSON schema.
