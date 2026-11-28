"""Shared look for the PySide6 windows: palettes, Fusion style, number formatting."""

from __future__ import annotations

import math
from typing import Dict, Optional

import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QGuiApplication, QPalette
from PySide6.QtWidgets import QApplication

# ---------------------------------------------------------------------------

LIGHT = dict(window="#f6f7f9", base="#ffffff", alt="#f3f4f6", text="#1d1f24", dim="#5c5f68", line="#d7d9de",
             header="#eef0f3", accent="#1c4f96", warn="#8a5300", bar="#9db7dc", bar_low="#c98a1a",
             spec="#b26a00", target="#5c5f68", select="#dbe7fb", primary="#1c4f96")
DARK = dict(window="#1f2024", base="#26282d", alt="#2c2e34", text="#e8e9ed", dim="#a3a5ad", line="#3a3d44",
            header="#2f3238", accent="#8ab8ff", warn="#ffcf6b", bar="#4f6f9f", bar_low="#c98a1a",
            spec="#ffb347", target="#a3a5ad", select="#2f4566", primary="#2f5ea8")


def system_prefers_dark() -> bool:
    hints = QGuiApplication.styleHints()
    try:
        return hints.colorScheme() == Qt.ColorScheme.Dark
    except AttributeError:  # Qt older than 6.5
        return False


def apply_theme(app: QApplication, dark: Optional[bool] = None) -> Dict[str, str]:
    """Fusion style with a light or dark palette (default: follow the system)."""
    colors = DARK if (system_prefers_dark() if dark is None else dark) else LIGHT
    app.setStyle("Fusion")
    pal = QPalette()
    pal.setColor(QPalette.ColorRole.Window, QColor(colors["window"]))
    pal.setColor(QPalette.ColorRole.Base, QColor(colors["base"]))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor(colors["alt"]))
    pal.setColor(QPalette.ColorRole.Text, QColor(colors["text"]))
    pal.setColor(QPalette.ColorRole.WindowText, QColor(colors["text"]))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor(colors["text"]))
    pal.setColor(QPalette.ColorRole.Button, QColor(colors["header"]))
    pal.setColor(QPalette.ColorRole.Highlight, QColor(colors["select"]))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor(colors["text"]))
    pal.setColor(QPalette.ColorRole.ToolTipBase, QColor(colors["base"]))
    pal.setColor(QPalette.ColorRole.ToolTipText, QColor(colors["text"]))
    pal.setColor(QPalette.ColorRole.PlaceholderText, QColor(colors["dim"]))
    for role in (QPalette.ColorRole.ButtonText, QPalette.ColorRole.Text, QPalette.ColorRole.WindowText):
        pal.setColor(QPalette.ColorGroup.Disabled, role, QColor(colors["dim"]))
    app.setPalette(pal)
    app.setStyleSheet(
        f"QToolBar{{border-bottom:1px solid {colors['line']};spacing:6px;padding:4px;}}"
        f"QTableView,QTableWidget,QTreeWidget{{border:1px solid {colors['line']};gridline-color:{colors['line']};}}"
        f"QHeaderView::section{{background:{colors['header']};color:{colors['text']};border:none;"
        f"border-right:1px solid {colors['line']};border-bottom:1px solid {colors['line']};padding:3px 6px;font-weight:600;}}"
        f"QFrame#section{{border:1px solid {colors['line']};border-radius:8px;background:{colors['base']};}}"
        f"QWidget#sectionHeader{{background:{colors['header']};border-top-left-radius:8px;border-top-right-radius:8px;}}"
        f"QLabel#dim{{color:{colors['dim']};}}"
        f"QLabel#warn{{color:{colors['warn']};}}"
        "QToolButton::menu-indicator{image:none;width:0px;}"
        f"QToolButton#primary{{background:{colors['primary']};color:#ffffff;border-radius:6px;padding:3px 10px;font-weight:600;}}"
        f"QToolButton#primary:disabled{{background:{colors['line']};color:{colors['dim']};}}"
        f"QFrame#stepDone{{border:1px solid {colors['line']};border-radius:7px;background:{colors['base']};}}"
        f"QFrame#stepTodo{{border:1px dashed {colors['line']};border-radius:7px;}}"
    )
    pg.setConfigOptions(antialias=True)
    return colors


def fmt(value, digits: int = 3) -> str:
    if value is None:
        return "-"
    try:
        v = float(value)
    except (TypeError, ValueError):
        return str(value)
    if not math.isfinite(v):
        return "-"
    return f"{v:.{digits}f}"


def fmt_g(value) -> str:
    if value is None:
        return "-"
    try:
        v = float(value)
    except (TypeError, ValueError):
        return str(value)
    return "-" if not math.isfinite(v) else f"{v:.6g}"


