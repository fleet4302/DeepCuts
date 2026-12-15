"""Command-line and batch processor for generating Deep Cuts beat maps."""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Optional, Sequence

from beatmap_core import AnalysisDebugData, BeatMap, analyze_track
from beatmap_core.audio_io import SUPPORTED_EXTENSIONS, export_to_ogg
from beatmap_core.tempo import LOW_CONFIDENCE_THRESHOLD


@dataclass
class BatchItemResult:
    """Result record for one processed audio file."""

    audio_path: Path
    json_path: Optional[Path]
    ogg_path: Optional[Path]
    beatmap: Optional[BeatMap]
    debug: Optional[AnalysisDebugData]
    skipped: bool = False
    error: Optional[str] = None


def collect_audio_files(input_path: Path, recursive: bool = False) -> List[Path]:
    """Collect supported audio files from a single file path or directory."""
    if input_path.is_file():
        if input_path.suffix.lower() not in SUPPORTED_EXTENSIONS:
            raise ValueError(
                f"Unsupported file '{input_path.name}'. Expected one of {sorted(SUPPORTED_EXTENSIONS)}"
            )
        return [input_path]
    if input_path.is_dir():
        iterator = input_path.rglob("*") if recursive else input_path.iterdir()
        files = [
            p for p in iterator if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS
        ]
        files.sort(key=lambda p: p.as_posix().lower())
        return files
    raise FileNotFoundError(f"Input path does not exist: {input_path}")


def process_batch(
    input_path: str | Path,
    output_dir: Optional[str | Path] = None,
    export_ogg: bool = False,
    recursive: bool = False,
    overwrite: bool = False,
    log_cb: Optional[Callable[[str], None]] = None,
) -> List[BatchItemResult]:
    """Analyze one audio file or a folder of audio files and write JSONs (+ optional OGG)."""
    in_path = Path(input_path)
    out_root = Path(output_dir) if output_dir else None
    if out_root is not None:
        out_root.mkdir(parents=True, exist_ok=True)

    audio_files = collect_audio_files(in_path, recursive=recursive)
    results: List[BatchItemResult] = []

    def _log(msg: str) -> None:
        if log_cb is not None:
            log_cb(msg)
        else:
            print(msg)

    if not audio_files:
        _log(f"No supported audio files found in {in_path}")
        return results

    for idx, audio_file in enumerate(audio_files, start=1):
        if out_root is not None:
            rel_parent = (
                audio_file.parent.relative_to(in_path)
                if (recursive and in_path.is_dir())
                else Path(".")
            )
            target_dir = out_root / rel_parent
        else:
            target_dir = audio_file.parent

        json_path = target_dir / f"{audio_file.stem}.json"
        ogg_path = (target_dir / f"{audio_file.stem}.ogg") if export_ogg else None

        if json_path.exists() and not overwrite:
            _log(f"[{idx}/{len(audio_files)}] Skipping existing: {json_path}")
            results.append(
                BatchItemResult(
                    audio_path=audio_file,
                    json_path=json_path,
                    ogg_path=ogg_path,
                    beatmap=None,
                    debug=None,
                    skipped=True,
                )
            )
            continue

        _log(f"[{idx}/{len(audio_files)}] Analyzing: {audio_file}")
        try:
            beatmap, debug = analyze_track(audio_file)
            if ogg_path is not None:
                export_to_ogg(audio_file, ogg_path)
                beatmap.audio_file = ogg_path.name
            beatmap.save_json(json_path)

            for line in debug.log_lines:
                _log(f"  {line}")
            if beatmap.tempo_confidence < LOW_CONFIDENCE_THRESHOLD:
                _log(
                    f"  [WARNING] Low tempo confidence ({beatmap.tempo_confidence:.2f}) on {audio_file.name}"
                )
            _log(f"  Saved JSON -> {json_path}")
            if ogg_path is not None:
                _log(f"  Exported OGG -> {ogg_path}")

            results.append(
                BatchItemResult(
                    audio_path=audio_file,
                    json_path=json_path,
                    ogg_path=ogg_path,
                    beatmap=beatmap,
                    debug=debug,
                )
            )
        except Exception as exc:
            _log(f"  [ERROR] Failed processing {audio_file.name}: {exc}")
            results.append(
                BatchItemResult(
                    audio_path=audio_file,
                    json_path=None,
                    ogg_path=None,
                    beatmap=None,
                    debug=None,
                    error=str(exc),
                )
            )

    return results


def build_parser() -> argparse.ArgumentParser:
    """Create CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="beatmap-cli",
        description="Analyze audio file(s) and generate Deep Cuts beat map JSONs.",
    )
    parser.add_argument(
        "input_path",
        help="Path to an audio file (.mp3/.wav/.flac/.ogg) or a folder of tracks.",
    )
    parser.add_argument(
        "--output-dir",
        default=None,
        help="Optional directory to write JSON (and OGG) outputs instead of next to source audio.",
    )
    parser.add_argument(
        "--export-ogg",
        action="store_true",
        help="Also export Vorbis .ogg files alongside generated JSONs for Godot user://songs.",
    )
    parser.add_argument(
        "--recursive",
        action="store_true",
        help="Recursively scan subdirectories when input_path is a folder.",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite existing .json beat maps instead of skipping them.",
    )
    parser.add_argument(
        "--log-file",
        default=None,
        help="Optional path to write the full analysis log.",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI entrypoint."""
    parser = build_parser()
    args = parser.parse_args(argv)

    log_lines: List[str] = []

    def _emit(line: str) -> None:
        print(line)
        log_lines.append(line)

    results = process_batch(
        input_path=args.input_path,
        output_dir=args.output_dir,
        export_ogg=args.export_ogg,
        recursive=args.recursive,
        overwrite=args.overwrite,
        log_cb=_emit,
    )

    if args.log_file:
        log_path = Path(args.log_file)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text("\n".join(log_lines) + "\n", encoding="utf-8")

    errors = sum(1 for r in results if r.error is not None)
    processed = sum(1 for r in results if not r.skipped and r.error is None)
    skipped = sum(1 for r in results if r.skipped)
    _emit(f"Done: {processed} generated, {skipped} skipped, {errors} failed.")
    return 1 if errors > 0 and processed == 0 else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
