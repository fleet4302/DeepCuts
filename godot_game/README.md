# Deep Cuts — Rhythm Core Prototype (Godot 4)

Portrait (1080x1920) Android rhythm prototype for **Deep Cuts**. Loads songs directly from `user://songs` (an `.ogg` or `.mp3` paired with a beat map `.json` of the same name) and ships with `sample_track` pre-seeded on first launch so you can test gameplay immediately.

---

## Where to Put Songs on Your Phone

1. Generate Godot-ready `.ogg` + `.json` files with the Beat Map Generator:
   ```powershell
   cd c:\Users\lbfra\DeepCuts\beatmap_generator
   .\.venv\Scripts\python.exe cli.py "C:\path\to\my_songs" --output-dir ".\godot_songs" --export-ogg
   ```
2. Launch the **Deep Cuts** app once on your phone so it creates its `songs` directory.
3. Copy each `<song>.ogg` (or `.mp3`) and `<song>.json` pair into the app's songs folder on your Android device:
   - **Primary `user://songs` path on Android**:
     `/Android/data/com.deepcuts.rhythm/files/songs/` (or `Android/data/com.deepcuts.rhythm/files/.godot/app_userdata/Deep Cuts/songs/` depending on your Android file manager / `adb` access).
   - Via `adb` (with USB debugging enabled):
     ```powershell
     adb push my_song.ogg "/sdcard/Android/data/com.deepcuts.rhythm/files/songs/"
     adb push my_song.json "/sdcard/Android/data/com.deepcuts.rhythm/files/songs/"
     ```
   - Press **Refresh** on the Song Select screen to pick up newly added tracks.

---

## Tweaking Timing Windows & Feel

Edit [`scripts/config.gd`](scripts/config.gd):
- `perfect_window_ms` (default `45.0`)
- `good_window_ms` (default `100.0`)
- `note_approach_ms` (default `1250.0`)
- `lead_in_ms` (default `1500.0`)

Use the in-app **Calibrate** screen (16-tap average against a 120 BPM click) to measure and save your device's audio latency offset. Enable **Debug: ON** during gameplay to view live `Audio Time`, `Output Latency`, `Offset`, and `Last Hit Error (ms)`.

---

## Building the Debug APK & Sideloading

### Export via Command Line
*(Uses Godot 4.4.1-stable for x86-64 SSE2 compatibility on this PC.)*
```powershell
c:\Users\lbfra\DeepCuts\tools\godot\Godot_v4.4.1-stable_win64_console.exe --headless --audio-driver Dummy --path c:\Users\lbfra\DeepCuts\godot_game --export-debug "Android" build/DeepCuts_Prototype_debug.apk
```

### Sideload onto Android Phone
- **Via USB (`adb`)**:
  ```powershell
  adb install -r c:\Users\lbfra\DeepCuts\godot_game\build\DeepCuts_Prototype_debug.apk
  ```
- **Without USB**: Copy `build\DeepCuts_Prototype_debug.apk` to your phone (Google Drive, USB file transfer, etc.) and open it in your phone's Files app (allow *Install unknown apps* if prompted).
