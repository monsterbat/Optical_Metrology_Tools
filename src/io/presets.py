"""Saved groups of analysis variables ("presets").

Presets hold the user's own column names, so they are kept in the user's
settings folder, not in the program folder: they survive updates, work when
the program folder is read-only (a packaged app), and never end up next to
the source code. The file format is the same JSON as before:
{"name": ["column", ...], ..., "_comment": "..."}.
"""

from __future__ import annotations

import json
import os
import platform
import shutil
from typing import Dict, List, Optional, Sequence, Tuple

import pandas as pd

from src.utils.csv_files import read_csv

APP_FOLDER = "Optical Metrology Tools"
FILE_NAME = "variable_presets.json"
COMMENT = "Groups of analysis variables saved in Optical Metrology Tools."
HEADER_WORDS = {"variable", "variables"}


def settings_dir() -> str:
    """Per-user settings folder. OMT_SETTINGS_DIR overrides it (tests, portable use)."""
    override = os.environ.get("OMT_SETTINGS_DIR")
    if override:
        return override
    home = os.path.expanduser("~")
    system = platform.system()
    if system == "Darwin":
        base = os.path.join(home, "Library", "Application Support")
    elif system == "Windows":
        base = os.environ.get("APPDATA") or os.path.join(home, "AppData", "Roaming")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(home, ".config")
    return os.path.join(base, APP_FOLDER)


def read_variable_list(path: str) -> List[str]:
    """Column names from the first column of a CSV or Excel file, top to bottom.

    A first cell reading 'Variable' is a header (the spec limits file format) and is skipped."""
    if path.lower().endswith((".xlsx", ".xls")):
        df = pd.read_excel(path, header=None)
    elif path.lower().endswith(".csv"):
        df = read_csv(path, header=None)
    else:
        raise ValueError("Choose a CSV or Excel file")
    if df.empty or df.shape[1] == 0:
        raise ValueError("The file is empty")
    names = [str(v).strip() for v in df.iloc[:, 0].dropna() if str(v).strip()]
    if names and names[0].lower() in HEADER_WORDS:
        names = names[1:]
    if not names:
        raise ValueError("No column names in the first column")
    seen, unique = set(), []
    for n in names:
        if n not in seen:
            seen.add(n)
            unique.append(n)
    return unique


class PresetStore:
    def __init__(self, folder: Optional[str] = None):
        self.path = os.path.join(folder or settings_dir(), FILE_NAME)
        self.presets: Dict[str, List[str]] = {}
        self.problem = ""  # why the file could not be read, shown to the user
        self.load()

    def load(self) -> None:
        self.presets, self.problem = {}, ""
        if not os.path.exists(self.path):
            return
        try:
            with open(self.path, encoding="utf-8") as fh:
                raw = json.load(fh)
            if not isinstance(raw, dict):
                raise ValueError("not a JSON object")
            for name, cols in raw.items():
                if name.startswith("_") or not isinstance(cols, list):
                    continue
                self.presets[str(name)] = [str(c) for c in cols]
        except (OSError, ValueError) as e:
            self.problem = f"Saved presets could not be read ({e}); a copy is kept as {FILE_NAME}.unreadable"

    def names(self) -> List[str]:
        return list(self.presets)

    def get(self, name: str) -> List[str]:
        return list(self.presets[name])

    def save(self, name: str, variables: Sequence[str]) -> None:
        name = name.strip()
        if not name:
            raise ValueError("Give the preset a name")
        if name.startswith("_"):
            raise ValueError("A preset name cannot start with _")
        if not variables:
            raise ValueError("Select at least one variable")
        self.presets[name] = list(variables)
        self._write()

    def delete(self, names: Sequence[str]) -> int:
        n = 0
        for name in names:
            if self.presets.pop(name, None) is not None:
                n += 1
        if n:
            self._write()
        return n

    def import_file(self, path: str, name: Optional[str] = None) -> Tuple[str, List[str]]:
        """New preset from the first column of a file; named after the file unless name is given."""
        variables = read_variable_list(path)
        name = name or os.path.splitext(os.path.basename(path))[0]
        self.save(name, variables)
        return name, variables

    def _write(self) -> None:
        folder = os.path.dirname(self.path)
        os.makedirs(folder, exist_ok=True)
        if self.problem and os.path.exists(self.path):  # keep the unreadable file instead of overwriting it
            shutil.copy2(self.path, self.path + ".unreadable")
            self.problem = ""
        data = dict(self.presets)
        data["_comment"] = COMMENT
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)
