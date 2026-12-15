"""Audio loading, ffmpeg fallback decoding, resampling, and OGG export."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import numpy as np
import soundfile as sf
from scipy.signal import resample_poly

SUPPORTED_EXTENSIONS = {".mp3", ".wav", ".flac", ".ogg"}
DEFAULT_ANALYSIS_SR = 44100


@dataclass
class AudioData:
    """Loaded audio buffers for both spectral analysis and real-time playback."""

    path: Path
    mono_analysis: np.ndarray
    analysis_sr: int
    playback_stereo: np.ndarray
    playback_sr: int
    duration_ms: int


def _subprocess_flags() -> int:
    """Suppress console windows when spawning ffmpeg from GUI on Windows."""
    if os.name == "nt":
        return getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return 0


def find_ffmpeg() -> Optional[str]:
    """Locate the ffmpeg executable on PATH or common WinGet locations."""
    found = shutil.which("ffmpeg")
    if found:
        return found
    if os.name == "nt":
        winget_root = Path.home() / "AppData/Local/Microsoft/WinGet/Packages"
        if winget_root.exists():
            for exe in winget_root.glob("*FFmpeg*/**/ffmpeg.exe"):
                return str(exe)
    return None


def _decode_via_ffmpeg(path: Path) -> tuple[np.ndarray, int]:
    """Decode any ffmpeg-supported audio file to float32 stereo/mono PCM via a temp WAV."""
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError(
            f"Could not decode '{path.name}' with soundfile and ffmpeg was not found on PATH."
        )
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
        tmp_path = Path(tmp.name)
    try:
        cmd = [
            ffmpeg,
            "-y",
            "-i",
            str(path),
            "-vn",
            "-acodec",
            "pcm_f32le",
            "-ar",
            str(DEFAULT_ANALYSIS_SR),
            str(tmp_path),
        ]
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=_subprocess_flags(),
            check=False,
        )
        if proc.returncode != 0:
            err = proc.stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"ffmpeg failed to decode '{path.name}': {err}")
        data, sr = sf.read(str(tmp_path), dtype="float32", always_2d=True)
        return data, int(sr)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def _resample_1d(samples: np.ndarray, src_sr: int, dst_sr: int) -> np.ndarray:
    """High-quality rational polyphase resampling for 1D float32 audio."""
    if src_sr == dst_sr or samples.size == 0:
        return samples.astype(np.float32, copy=False)
    gcd = int(np.gcd(src_sr, dst_sr))
    up = dst_sr // gcd
    down = src_sr // gcd
    resampled = resample_poly(samples.astype(np.float64, copy=False), up, down)
    return resampled.astype(np.float32)


def _to_stereo(data: np.ndarray) -> np.ndarray:
    """Convert (N, C) audio array to contiguous (N, 2) float32 array."""
    if data.ndim == 1:
        stereo = np.column_stack((data, data))
    elif data.shape[1] == 1:
        stereo = np.repeat(data, 2, axis=1)
    elif data.shape[1] >= 2:
        stereo = data[:, :2]
    else:
        stereo = np.zeros((len(data), 2), dtype=np.float32)
    peak = float(np.max(np.abs(stereo))) if stereo.size else 0.0
    if peak > 1.0:
        stereo = stereo / peak
    return np.ascontiguousarray(stereo, dtype=np.float32)


def load_audio(path: str | Path, analysis_sr: int = DEFAULT_ANALYSIS_SR) -> AudioData:
    """Load an audio file (mp3, wav, flac, ogg) into analysis & playback buffers."""
    audio_path = Path(path)
    if not audio_path.exists():
        raise FileNotFoundError(f"Audio file not found: {audio_path}")
    if audio_path.suffix.lower() not in SUPPORTED_EXTENSIONS:
        raise ValueError(
            f"Unsupported audio format '{audio_path.suffix}'. Supported: {sorted(SUPPORTED_EXTENSIONS)}"
        )

    try:
        raw, src_sr = sf.read(str(audio_path), dtype="float32", always_2d=True)
        src_sr = int(src_sr)
    except Exception:
        raw, src_sr = _decode_via_ffmpeg(audio_path)

    if raw.size == 0:
        raise ValueError(f"Audio file '{audio_path.name}' contains no samples.")

    playback_stereo = _to_stereo(raw)
    mono_src = np.mean(raw, axis=1, dtype=np.float32)
    mono_analysis = _resample_1d(mono_src, src_sr, analysis_sr)
    duration_ms = max(1, int(round(len(mono_src) * 1000.0 / float(src_sr))))

    return AudioData(
        path=audio_path,
        mono_analysis=mono_analysis,
        analysis_sr=analysis_sr,
        playback_stereo=playback_stereo,
        playback_sr=src_sr,
        duration_ms=duration_ms,
    )


def export_to_ogg(src_path: str | Path, dst_path: str | Path, quality: int = 5) -> Path:
    """Convert or copy an audio file to Vorbis .ogg for Godot 4 user://songs."""
    src = Path(src_path)
    dst = Path(dst_path)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if src.suffix.lower() == ".ogg":
        if src.resolve() != dst.resolve():
            shutil.copy2(src, dst)
        return dst

    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("ffmpeg is required to export .ogg files but was not found on PATH.")
    cmd = [
        ffmpeg,
        "-y",
        "-i",
        str(src),
        "-vn",
        "-c:a",
        "libvorbis",
        "-q:a",
        str(quality),
        str(dst),
    ]
    proc = subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=_subprocess_flags(),
        check=False,
    )
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"ffmpeg failed converting '{src.name}' to ogg: {err}")
    return dst
