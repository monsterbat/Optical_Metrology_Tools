#!/usr/bin/env python3
"""Optical Metrology Tools - main window (PySide6).

Usage:
  python app/main_qt.py [--open data.csv] [--limits limits.csv]
  python app/main_qt.py --open data.csv --limits limits.csv --dedupe --select COL --screenshot out.png [--dark|--light]
  python app/main_qt.py --open data.csv --limits limits.csv --show box|corr [--screenshot out.png]
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--open")
    ap.add_argument("--sheet")
    ap.add_argument("--first-row", type=int, default=2)
    ap.add_argument("--limits")
    ap.add_argument("--dedupe", action="store_true")
    ap.add_argument("--select")
    ap.add_argument("--tab", type=int, default=0)
    ap.add_argument("--show", choices=["box", "corr"], help="also open the box plot or correlation window")
    ap.add_argument("--screenshot")
    theme = ap.add_mutually_exclusive_group()
    theme.add_argument("--dark", action="store_true")
    theme.add_argument("--light", action="store_true")
    args = ap.parse_args(argv)

    from PySide6.QtWidgets import QApplication
    from src.qt.main_window import MainWindow
    from src.qt.theme import apply_theme

    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName("Optical Metrology Tools")
    colors = apply_theme(app, True if args.dark else (False if args.light else None))
    window = MainWindow(colors)
    if args.open:
        window.open_path(args.open, args.sheet, args.first_row)
        if args.limits:
            window.load_limits_path(args.limits)
        if args.dedupe:
            window.remove_duplicates()
        if args.select:
            window.select_column(args.select)
        window.tabs.setCurrentIndex(args.tab)
    window.show()
    shown = window
    if args.open and args.show:
        shown = (window.open_box_plot if args.show == "box" else window.open_correlation)() or window
    if args.screenshot:
        for _ in range(5):
            app.processEvents()
        shown.grab().save(args.screenshot)
        return 0
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
