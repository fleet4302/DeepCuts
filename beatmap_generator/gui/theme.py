"""Minimal dark theme palette, lane colors, and Qt stylesheet for Deep Cuts."""

from __future__ import annotations

LANE_NAMES = ("KICK / 808", "SNARE / CLAP", "HI-HAT")

# Deep Cuts dark palette with crisp per-lane accents
LANE_COLORS = (
    "#7CFF6B",  # Lane 0: Kick / 808 (acid green)
    "#FFB84D",  # Lane 1: Snare / Clap (amber)
    "#FF4D8D",  # Lane 2: Hi-Hat (hot magenta)
)

SECTION_COLORS = {
    "intro": "#3A5A6E",
    "verse": "#2C4257",
    "hook": "#6B4E23",
    "drop": "#732346",
    "outro": "#39414C",
}

BG_WINDOW = "#0D0F12"
BG_PANEL = "#151920"
BG_SURFACE = "#1C212B"
BORDER_COLOR = "#262D3A"
TEXT_PRIMARY = "#E6EDF3"
TEXT_MUTED = "#8B949E"
ACCENT_GREEN = "#7CFF6B"
WARN_MAGENTA = "#FF4D8D"


APP_STYLESHEET = f"""
QMainWindow, QWidget {{
    background-color: {BG_WINDOW};
    color: {TEXT_PRIMARY};
    font-family: "Segoe UI", "Inter", sans-serif;
    font-size: 12px;
}}

QFrame#panel, QGroupBox {{
    background-color: {BG_PANEL};
    border: 1px solid {BORDER_COLOR};
    border-radius: 6px;
}}

QGroupBox {{
    margin-top: 10px;
    padding: 10px 8px 8px 8px;
    font-weight: 600;
    color: {TEXT_MUTED};
}}

QGroupBox::title {{
    subcontrol-origin: margin;
    subcontrol-position: top left;
    padding: 0 6px;
    left: 8px;
}}

QPushButton {{
    background-color: {BG_SURFACE};
    color: {TEXT_PRIMARY};
    border: 1px solid {BORDER_COLOR};
    border-radius: 4px;
    padding: 5px 10px;
    font-weight: 500;
}}

QPushButton:hover {{
    border-color: #465368;
    background-color: #232A36;
}}

QPushButton:pressed {{
    background-color: #13171E;
}}

QPushButton:disabled {{
    color: #555D68;
    background-color: #12151B;
}}

QPushButton#primaryBtn {{
    background-color: #1B3320;
    border-color: #3D7A38;
    color: {ACCENT_GREEN};
    font-weight: 600;
}}

QPushButton#primaryBtn:hover {{
    background-color: #24452B;
}}

QComboBox, QSpinBox {{
    background-color: {BG_SURFACE};
    border: 1px solid {BORDER_COLOR};
    border-radius: 4px;
    padding: 4px 8px;
    color: {TEXT_PRIMARY};
}}

QPlainTextEdit, QListWidget {{
    background-color: #0F1217;
    border: 1px solid {BORDER_COLOR};
    border-radius: 4px;
    color: {TEXT_PRIMARY};
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 11px;
}}

QListWidget::item {{
    padding: 4px 6px;
    border-bottom: 1px solid #181D25;
}}

QListWidget::item:selected {{
    background-color: #212A36;
    color: {ACCENT_GREEN};
}}

QSlider::groove:horizontal {{
    height: 4px;
    background: #232A36;
    border-radius: 2px;
}}

QSlider::handle:horizontal {{
    background: {ACCENT_GREEN};
    width: 12px;
    height: 12px;
    margin: -4px 0;
    border-radius: 6px;
}}

QProgressBar {{
    background-color: #12161C;
    border: 1px solid {BORDER_COLOR};
    border-radius: 3px;
    height: 10px;
    text-align: center;
}}

QProgressBar::chunk {{
    background-color: {ACCENT_GREEN};
}}

QLabel#warningBanner {{
    background-color: #381423;
    border: 1px solid {WARN_MAGENTA};
    border-radius: 5px;
    color: #FFD4E3;
    padding: 6px 10px;
    font-weight: 600;
}}
"""
