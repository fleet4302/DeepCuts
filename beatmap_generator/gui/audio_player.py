"""Sample-accurate audio playback engine with optional synthesized hit-clicks."""

from __future__ import annotations

import threading
import time
from typing import Dict, List, Optional, Tuple

import numpy as np

try:
    import sounddevice as sd
except Exception:  # pragma: no cover - fallback when PortAudio is unavailable
    sd = None

from beatmap_core.schema import Note


class AudioPlayer:
    """Real-time stereo audio player with sample-cursor timing and lane hit-clicks."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._stereo: Optional[np.ndarray] = None
        self._sr: int = 44100
        self._total_samples: int = 0
        self._cursor: int = 0
        self._playing: bool = False
        self._volume: float = 0.85
        self._clicks_enabled: bool = False
        self._click_events: List[Tuple[int, int]] = []  # sorted (sample_idx, lane)
        self._next_click_idx: int = 0
        self._active_clicks: List[Tuple[int, int]] = []  # (lane, offset_in_click)
        self._click_waves: Dict[int, np.ndarray] = {}
        self._stream: Optional[object] = None
        self._output_latency_samples: int = 0
        self._last_callback_mono: float = 0.0
        self._last_callback_cursor: int = 0

    def _build_click_waves(self, sr: int) -> None:
        """Precompute short, crisp percussive click waveforms per lane."""
        dur_samples = max(64, int(round(0.024 * sr)))
        t = np.arange(dur_samples, dtype=np.float32) / float(sr)
        env = np.exp(-t * 160.0)
        freqs = {0: 440.0, 1: 880.0, 2: 1480.0}
        self._click_waves = {
            lane: (0.28 * np.sin(2.0 * np.pi * freq * t) * env).astype(np.float32)
            for lane, freq in freqs.items()
        }

    def load_buffer(self, stereo: np.ndarray, sr: int) -> None:
        """Load a (N, 2) float32 playback buffer and reset cursor to start."""
        self.stop()
        with self._lock:
            self._stereo = np.ascontiguousarray(stereo, dtype=np.float32)
            self._sr = int(sr)
            self._total_samples = len(self._stereo)
            self._cursor = 0
            self._last_callback_cursor = 0
            self._active_clicks.clear()
            self._build_click_waves(self._sr)
            self._resync_click_pointer_locked()

    def set_click_notes(self, notes: List[Note]) -> None:
        """Update note timestamps used when hit-click feedback is enabled."""
        with self._lock:
            sr = self._sr
            events = sorted(
                (max(0, int(round(n.time_ms * sr / 1000.0))), int(n.lane))
                for n in notes
            )
            self._click_events = events
            self._resync_click_pointer_locked()

    def _resync_click_pointer_locked(self) -> None:
        """Advance _next_click_idx to the first note at or after _cursor."""
        cur = self._cursor
        lo, hi = 0, len(self._click_events)
        while lo < hi:
            mid = (lo + hi) // 2
            if self._click_events[mid][0] < cur:
                lo = mid + 1
            else:
                hi = mid
        self._next_click_idx = lo

    def set_clicks_enabled(self, enabled: bool) -> None:
        """Enable or disable synthesized note hit clicks."""
        with self._lock:
            self._clicks_enabled = bool(enabled)
            self._active_clicks.clear()
            self._resync_click_pointer_locked()

    def set_volume(self, volume: float) -> None:
        """Set playback volume in [0.0, 1.0]."""
        with self._lock:
            self._volume = float(np.clip(volume, 0.0, 1.0))

    @property
    def is_playing(self) -> bool:
        """Return whether audio is currently playing."""
        with self._lock:
            return self._playing

    @property
    def has_audio(self) -> bool:
        """Return whether a buffer is loaded."""
        with self._lock:
            return self._stereo is not None and self._total_samples > 0

    @property
    def duration_ms(self) -> int:
        """Return loaded audio duration in milliseconds."""
        with self._lock:
            if self._total_samples <= 0 or self._sr <= 0:
                return 0
            return int(round(self._total_samples * 1000.0 / float(self._sr)))

    def current_time_ms(self) -> int:
        """Return latency-compensated playback position in milliseconds."""
        with self._lock:
            if self._total_samples <= 0 or self._sr <= 0:
                return 0
            if self._playing and self._last_callback_mono > 0.0:
                elapsed_sec = max(0.0, time.monotonic() - self._last_callback_mono)
                est_samples = self._last_callback_cursor + int(round(elapsed_sec * self._sr))
                heard_samples = max(0, min(self._total_samples, est_samples - self._output_latency_samples))
            else:
                heard_samples = max(0, min(self._total_samples, self._cursor))
            return int(round(heard_samples * 1000.0 / float(self._sr)))

    def _ensure_stream(self) -> None:
        """Open sounddevice OutputStream if not already open."""
        if sd is None:
            raise RuntimeError("sounddevice is not available.")
        if self._stream is not None:
            return
        stream = sd.OutputStream(
            samplerate=self._sr,
            channels=2,
            dtype="float32",
            blocksize=512,
            callback=self._audio_callback,
        )
        lat_sec = float(getattr(stream, "latency", 0.0) or 0.0)
        self._output_latency_samples = int(round(lat_sec * self._sr))
        stream.start()
        self._stream = stream

    def _audio_callback(self, outdata: np.ndarray, frames: int, time_info, status) -> None:
        """PortAudio callback feeding audio frames and optional hit clicks."""
        outdata.fill(0.0)
        with self._lock:
            if not self._playing or self._stereo is None:
                return
            start = self._cursor
            end = min(self._total_samples, start + frames)
            count = end - start
            if count > 0:
                outdata[:count] = self._stereo[start:end] * self._volume

            if self._clicks_enabled and count > 0:
                # Trigger any clicks landing in [start, end)
                while self._next_click_idx < len(self._click_events):
                    ev_sample, lane = self._click_events[self._next_click_idx]
                    if ev_sample >= end:
                        break
                    if ev_sample >= start:
                        offset = ev_sample - start
                        wave = self._click_waves.get(lane)
                        if wave is not None:
                            take = min(len(wave), frames - offset)
                            outdata[offset : offset + take, 0] += wave[:take]
                            outdata[offset : offset + take, 1] += wave[:take]
                            if take < len(wave):
                                self._active_clicks.append((lane, take))
                    self._next_click_idx += 1

                # Continue clicks that spilled across previous block boundary
                still_active: List[Tuple[int, int]] = []
                for lane, pos in self._active_clicks:
                    wave = self._click_waves.get(lane)
                    if wave is None:
                        continue
                    rem = len(wave) - pos
                    take = min(rem, frames)
                    if take > 0:
                        outdata[:take, 0] += wave[pos : pos + take]
                        outdata[:take, 1] += wave[pos : pos + take]
                    if pos + take < len(wave):
                        still_active.append((lane, pos + take))
                self._active_clicks = still_active

            np.clip(outdata, -1.0, 1.0, out=outdata)
            self._cursor = end
            self._last_callback_cursor = start
            self._last_callback_mono = time.monotonic()
            if end >= self._total_samples:
                self._playing = False

    def play(self) -> None:
        """Start or resume playback from current cursor."""
        with self._lock:
            if self._stereo is None or self._total_samples <= 0:
                return
            if self._cursor >= self._total_samples:
                self._cursor = 0
                self._resync_click_pointer_locked()
            self._last_callback_cursor = self._cursor
            self._last_callback_mono = time.monotonic()
        self._ensure_stream()
        with self._lock:
            self._playing = True

    def pause(self) -> None:
        """Pause playback at the current position."""
        with self._lock:
            self._playing = False

    def toggle_play_pause(self) -> bool:
        """Toggle playback and return new is_playing state."""
        if self.is_playing:
            self.pause()
            return False
        self.play()
        return True

    def stop(self) -> None:
        """Stop playback and rewind cursor to 0."""
        with self._lock:
            self._playing = False
            self._cursor = 0
            self._last_callback_cursor = 0
            self._last_callback_mono = 0.0
            self._active_clicks.clear()
            self._resync_click_pointer_locked()

    def seek_ms(self, target_ms: int) -> None:
        """Seek playback cursor to target_ms."""
        with self._lock:
            if self._total_samples <= 0:
                return
            sample = int(round(max(0, target_ms) * self._sr / 1000.0))
            self._cursor = max(0, min(self._total_samples, sample))
            self._last_callback_cursor = self._cursor
            self._last_callback_mono = time.monotonic()
            self._active_clicks.clear()
            self._resync_click_pointer_locked()

    def close(self) -> None:
        """Stop and close the underlying PortAudio stream."""
        self.stop()
        stream = self._stream
        self._stream = None
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass
