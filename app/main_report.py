#!/usr/bin/env python3
"""Process capability report (PySide6).

Usage:
  python app/main_report.py --data measurements.csv --limits limits.csv [--variables A,B]
  python app/main_report.py ... --screenshot out.png [--dark|--light] [--scroll-to VAR]
  python app/main_report.py ... --selftest        # build the report, print a summary, exit

The data rows keep their order (within sigma uses moving ranges).
"""

import argparse
import json
import os
import shutil
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import pandas as pd  # noqa: E402

from src.utils.csv_files import read_csv  # noqa: E402


def read_table(path: str, sheet=None) -> pd.DataFrame:
    if path.lower().endswith((".xlsx", ".xls")):
        return pd.read_excel(path, sheet_name=sheet or 0)
    return read_csv(path)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", required=True)
    ap.add_argument("--sheet")
    ap.add_argument("--limits")
    ap.add_argument("--variables", help="comma-separated column names (default: all numeric columns)")
    ap.add_argument("--jmp-version", type=int, default=19)
    ap.add_argument("--title", default="")
    ap.add_argument("--screenshot")
    ap.add_argument("--scroll-to")
    theme = ap.add_mutually_exclusive_group()
    theme.add_argument("--dark", action="store_true")
    theme.add_argument("--light", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--delete-inputs", action="store_true",
                    help="remove the data and limits files after loading (used for temporary hand-off files)")
    args = ap.parse_args(argv)

    data = read_table(args.data, args.sheet)
    limits = read_table(args.limits) if args.limits else None
    variables = [v for v in args.variables.split(",") if v] if args.variables else None
    if args.delete_inputs:
        folder = os.path.dirname(os.path.abspath(args.data))
        for p in (args.data, args.limits):
            if p and os.path.exists(p):
                os.remove(p)
        if os.path.basename(folder).startswith("omt_report_") and not os.listdir(folder):
            shutil.rmtree(folder, ignore_errors=True)

    from PySide6.QtWidgets import QApplication
    from src.qt.report_model import ReportModel
    from src.qt.report_window import CapabilityReportWindow, apply_theme

    app = QApplication.instance() or QApplication(sys.argv[:1])
    dark = True if args.dark else (False if args.light else None)
    colors = apply_theme(app, dark)
    report = ReportModel(data, limits, variables, jmp_version=args.jmp_version)
    if args.selftest:
        print(json.dumps({"processes": report.names(), "skipped": report.skipped,
                          "ppk": {n: report.variables[n].capability.ppk for n in report.names()},
                          "distribution": {n: report.variables[n].fit.key for n in report.names()}}))
        return 0
    name = args.title or os.path.basename(args.data)
    window = CapabilityReportWindow(report, colors, name, None if args.delete_inputs else args.data)
    window.show()
    if args.screenshot:
        app.processEvents()
        if args.scroll_to:
            window.scroll_to(args.scroll_to)
        for _ in range(5):
            app.processEvents()
        window.grab().save(args.screenshot)
        return 0
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
