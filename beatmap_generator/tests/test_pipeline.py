"""Automated test suite for analysis core, CLI batching, and headless GUI."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from collections import deque
from pathlib import Path

from beatmap_core import (
    DIFFICULTIES,
    VALID_SECTION_LABELS,
    BeatMap,
    analyze_track,
    validate_beatmap,
)
from beatmap_core.audio_io import find_ffmpeg
from beatmap_core.tempo import LOW_CONFIDENCE_THRESHOLD
from cli import process_batch
from tests.synth_tracks import generate_ambient_drone_track, generate_pluggnb_test_track


def _max_nps_in_1s_window(notes) -> int:
    q = deque()
    best = 0
    for n in sorted(notes, key=lambda x: x.time_ms):
        q.append(n.time_ms)
        while q and (n.time_ms - q[0]) >= 1000:
            q.popleft()
        best = max(best, len(q))
    return best


class TestBeatMapGenerator(unittest.TestCase):
    """Verify analysis accuracy, charting constraints, CLI batching, and GUI editing."""

    def test_pluggnb_analysis_swing_holds_silence_and_nudge(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            wav_path, swung_claps_ms, (sil_start, sil_end) = generate_pluggnb_test_track(
                Path(tmpdir) / "pluggnb_test.wav"
            )
            beatmap, debug = analyze_track(wav_path)

            self.assertEqual(validate_beatmap(beatmap), [])
            # Tempo around 140 BPM (or exact harmonic match within tolerance) with solid confidence
            self.assertGreaterEqual(beatmap.tempo_confidence, LOW_CONFIDENCE_THRESHOLD)
            self.assertTrue(
                130.0 <= beatmap.tempo <= 150.0,
                f"Expected ~140 BPM, got {beatmap.tempo}",
            )

            # Lane 0 sustained 808s should produce hold notes
            hard_holds = [n for n in beatmap.difficulties["hard"] if n.lane == 0 and n.type == "hold"]
            self.assertGreaterEqual(len(hard_holds), 2, "Expected Lane 0 808 hold notes")
            for h in hard_holds:
                self.assertGreaterEqual(h.duration_ms or 0, 240)

            # Swung claps (+34 ms) should remain un-snapped (outside 22 ms snap tolerance)
            un_snapped_l1 = [
                ev for ev in debug.onsets_by_lane[1] if not ev.was_snapped and 10000 <= ev.raw_time_ms <= 29500
            ]
            self.assertGreater(len(un_snapped_l1), 0, "Expected swung Lane 1 claps to stay un-snapped")

            # Strict silence exclusion (30.0s .. 33.0s -> check interior 30.2s .. 32.8s)
            for diff in DIFFICULTIES:
                for note in beatmap.difficulties[diff]:
                    self.assertFalse(
                        sil_start + 200 <= note.time_ms <= sil_end - 200,
                        f"Note placed inside silence on {diff}: {note}",
                    )

            # Difficulty rules & playability caps
            easy_notes = beatmap.difficulties["easy"]
            normal_notes = beatmap.difficulties["normal"]
            hard_notes = beatmap.difficulties["hard"]
            self.assertGreater(len(easy_notes), 5)
            self.assertGreater(len(normal_notes), len(easy_notes))
            self.assertGreaterEqual(len(hard_notes), len(normal_notes))

            for n in easy_notes:
                self.assertIn(n.lane, (0, 1), "Easy must only use lanes 0 and 1")
            # No chords in Easy
            easy_times = [n.time_ms for n in easy_notes]
            self.assertEqual(len(easy_times), len(set(easy_times)), "Easy must not contain chords")

            self.assertLessEqual(_max_nps_in_1s_window(easy_notes), 3)
            self.assertLessEqual(_max_nps_in_1s_window(normal_notes), 5)
            self.assertLessEqual(_max_nps_in_1s_window(hard_notes), 8)

            # Max 2-lane chords on Normal & Hard + no same-lane hold overlap
            for diff in DIFFICULTIES:
                notes = beatmap.difficulties[diff]
                by_t = {}
                by_lane = {0: [], 1: [], 2: []}
                for n in notes:
                    by_t.setdefault(n.time_ms, []).append(n)
                    by_lane[n.lane].append(n)
                for t_ms, group in by_t.items():
                    self.assertLessEqual(len(group), 2, f"{diff} exceeded 2-lane chord cap at {t_ms} ms")
                for lane, l_notes in by_lane.items():
                    for i, n in enumerate(l_notes):
                        if n.type == "hold" and i + 1 < len(l_notes):
                            self.assertLess(
                                n.time_ms + (n.duration_ms or 0),
                                l_notes[i + 1].time_ms,
                                f"Hold overlap on {diff} lane {lane}",
                            )

            # Sections check
            self.assertGreaterEqual(len(beatmap.sections), 2)
            self.assertEqual(beatmap.sections[0].start_ms, 0)
            self.assertEqual(beatmap.sections[-1].end_ms, beatmap.duration_ms)
            for sec in beatmap.sections:
                self.assertIn(sec.label, VALID_SECTION_LABELS)
            drop_secs = [s for s in beatmap.sections if s.label == "drop"]
            intro_secs = [s for s in beatmap.sections if s.label == "intro"]
            if drop_secs and intro_secs:
                self.assertGreater(max(s.intensity for s in drop_secs), intro_secs[0].intensity)

            # Nudge + JSON roundtrip
            first_before = easy_notes[0].time_ms
            beatmap.apply_nudge(50)
            self.assertEqual(beatmap.offset_ms, 50)
            self.assertEqual(beatmap.difficulties["easy"][0].time_ms, first_before + 50)

            json_out = Path(tmpdir) / "pluggnb_test.json"
            beatmap.save_json(json_out)
            reloaded = BeatMap.load_json(json_out)
            self.assertEqual(reloaded.offset_ms, 50)
            self.assertEqual(len(reloaded.difficulties["hard"]), len(hard_notes))
            self.assertEqual(validate_beatmap(reloaded), [])

    def test_ambient_drone_triggers_low_confidence_warning(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            drone_path = generate_ambient_drone_track(Path(tmpdir) / "drone.wav")
            beatmap, debug = analyze_track(drone_path)
            self.assertLess(beatmap.tempo_confidence, LOW_CONFIDENCE_THRESHOLD)
            self.assertGreater(len(debug.warnings), 0)

    def test_cli_batch_formats_and_ogg_export(self) -> None:
        ffmpeg = find_ffmpeg()
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            in_dir = root / "songs"
            out_dir = root / "godot_out"
            in_dir.mkdir()

            wav_src, _, _ = generate_pluggnb_test_track(in_dir / "track_wav.wav")
            if ffmpeg:
                subprocess.run(
                    [ffmpeg, "-y", "-i", str(wav_src), "-b:a", "128k", str(in_dir / "track_mp3.mp3")],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    check=True,
                )
                subprocess.run(
                    [ffmpeg, "-y", "-i", str(wav_src), "-c:a", "libvorbis", str(in_dir / "track_ogg.ogg")],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    check=True,
                )

            # Default mode: JSON next to source audio
            res_default = process_batch(in_dir, overwrite=True, log_cb=lambda _m: None)
            expected_count = 3 if ffmpeg else 1
            self.assertEqual(len(res_default), expected_count)
            for item in res_default:
                self.assertIsNone(item.error)
                self.assertTrue(item.json_path.exists())
                self.assertEqual(item.json_path.parent, in_dir)

            # Output-dir + --export-ogg mode
            res_ogg = process_batch(
                in_dir,
                output_dir=out_dir,
                export_ogg=True,
                overwrite=True,
                log_cb=lambda _m: None,
            )
            self.assertEqual(len(res_ogg), expected_count)
            for item in res_ogg:
                self.assertIsNone(item.error)
                self.assertTrue(item.json_path.exists())
                self.assertTrue(item.ogg_path.exists())
                self.assertEqual(item.json_path.parent, out_dir)
                bm = BeatMap.load_json(item.json_path)
                self.assertTrue(bm.audio_file.endswith(".ogg"))

    def test_headless_gui_smoke(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from gui.main_window import MainWindow

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmpdir:
            wav_path, _, _ = generate_pluggnb_test_track(Path(tmpdir) / "gui_test.wav")
            beatmap, debug = analyze_track(wav_path)
            json_path = Path(tmpdir) / "gui_test.json"

            win = MainWindow()
            win.set_beatmap(beatmap, debug, json_path=json_path, dirty=False)

            initial_normal = len(win._beatmap.difficulties["normal"])
            # Add a new note on lane 2 at 500 ms via highway editing API
            action = win._highway.add_or_delete_at(lane=2, time_ms=500)
            self.assertEqual(action, "added")
            self.assertEqual(len(win._beatmap.difficulties["normal"]), initial_normal + 1)

            # Apply nudge and toggle debug view
            win.apply_nudge(-15)
            self.assertEqual(win._beatmap.offset_ms, -15)
            win._debug_toggle.setChecked(False)
            self.assertFalse(win._debug_widget.isVisible())
            win._debug_toggle.setChecked(True)

            # Save edits back to JSON
            saved = win.save_json()
            self.assertEqual(saved, json_path)
            reloaded = BeatMap.load_json(json_path)
            self.assertEqual(reloaded.offset_ms, -15)
            self.assertEqual(len(reloaded.difficulties["normal"]), initial_normal + 1)
            win.close()
            app.processEvents()


if __name__ == "__main__":
    unittest.main()
