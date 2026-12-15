"""Desktop entrypoint for the Deep Cuts Beat Map Generator."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Optional, Sequence


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Launch the PySide6 desktop GUI, or delegate to CLI if 'cli'/'batch' is passed."""
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] in {"cli", "batch"}:
        from cli import main as cli_main

        return cli_main(args[1:])

    initial_path: Optional[Path] = None
    if args:
        candidate = args[1] if args[0] == "--gui" and len(args) > 1 else args[0]
        if not candidate.startswith("-"):
            initial_path = Path(candidate)

    from gui.main_window import run_gui

    return run_gui(initial_path=initial_path)


if __name__ == "__main__":
    raise SystemExit(main())
