"""Open the PySide6 report from the classic tkinter window.

The two toolkits each need their own event loop, so the report runs as a
separate process. Data and limits are handed over through temporary CSV files
that the report deletes right after loading them.
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import tempfile
from typing import List, Optional, Sequence

import pandas as pd

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
ENTRY = os.path.join(ROOT, "app", "main_report.py")


def qt_available() -> bool:
    """True when the report can run: PySide6 and pyqtgraph installed, not a frozen app."""
    if getattr(sys, "frozen", False):
        return False
    return all(importlib.util.find_spec(m) is not None for m in ("PySide6", "pyqtgraph"))


def write_handoff(data: pd.DataFrame, limits: Optional[pd.DataFrame],
                  variables: Sequence[str]) -> List[str]:
    folder = tempfile.mkdtemp(prefix="omt_report_")
    data_csv = os.path.join(folder, "data.csv")
    cols = [v for v in variables if v in data.columns] or list(data.columns)
    data[cols].to_csv(data_csv, index=False)  # row order kept for moving ranges
    limits_csv = ""
    if limits is not None:
        limits_csv = os.path.join(folder, "limits.csv")
        limits.to_csv(limits_csv, index=False)
    return [folder, data_csv, limits_csv]


def build_command(data_csv: str, limits_csv: str, variables: Sequence[str], title: str = "") -> List[str]:
    cmd = [sys.executable, ENTRY, "--data", data_csv, "--delete-inputs"]
    if limits_csv:
        cmd += ["--limits", limits_csv]
    if variables:
        cmd += ["--variables", ",".join(variables)]
    if title:
        cmd += ["--title", title]
    return cmd


def launch_report(data: pd.DataFrame, limits: Optional[pd.DataFrame], variables: Sequence[str],
                  title: str = "") -> subprocess.Popen:
    _folder, data_csv, limits_csv = write_handoff(data, limits, variables)
    return subprocess.Popen(build_command(data_csv, limits_csv, variables, title), cwd=ROOT)
