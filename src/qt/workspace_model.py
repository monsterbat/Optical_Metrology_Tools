"""State behind the main window, free of any Qt code.

Wraps PythonPCCore (loading, AAB duplicate removal, outlier exclusion, spec
limits) and adds what the window needs to show: original row numbers, a
record of excluded rows with the reason, the analysis variables, spec limits
edited by hand, per-variable distribution choices, and the step status.

Row numbers: after loading, the DataFrame index is the 1-based data row
number in the file, and it is preserved through cleaning.
"""

from __future__ import annotations

import io
import contextlib
import os
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from src.core.data_processor import PythonPCCore, quantile_range_bounds
from src.core import capability_engine as ce
from src.qt.report_model import ReportModel

LIMIT_COLUMNS = ["Variable", "LSL", "USL", "Target"]
NUMERIC_SHARE = 0.9  # a text column counts as a measurement when at least 90 % of its filled cells are numbers
DIST_NAME = dict(ce.DISPLAY_NAMES)                                  # key -> display name
DIST_KEY = {v.lower(): k for k, v in ce.DISPLAY_NAMES.items()}       # display name -> key
DIST_KEY.update({k: k for k in ce.DISPLAY_NAMES})                    # keys are accepted too


@dataclass
class Step:
    name: str
    done: bool
    detail: str


def _quiet(fn, *args, **kwargs):
    """Run a PythonPCCore call without its console prints."""
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*args, **kwargs)


class WorkspaceModel:
    def __init__(self):
        self.core = PythonPCCore()
        self.core.save_excluded_files = False  # excluded rows are listed in the window, not written next to the data
        self.variables: List[str] = []
        self.text_cells: Dict[str, int] = {}  # column -> text cells ignored when the column was read as numbers
        self.distributions: Dict[str, str] = {}  # variable -> engine key; missing = Best Fit
        self.excluded = pd.DataFrame()
        self.duplicates_removed: Optional[int] = None
        self.outliers_removed: Optional[int] = None
        self.log: List[str] = []

    # -- data ---------------------------------------------------------------
    @property
    def data(self) -> Optional[pd.DataFrame]:
        return self.core.processed_data

    @property
    def raw(self) -> Optional[pd.DataFrame]:
        return self.core.raw_data

    @property
    def file_name(self) -> str:
        return os.path.basename(self.core.file_path) if self.core.file_path else ""

    def sheets(self, path: str) -> List[str]:
        return self.core.get_excel_sheets(path)

    def load(self, path: str, sheet: Optional[str] = None, first_data_row: int = 2) -> None:
        """Load a CSV or Excel file. Row 1 is the header; data starts at first_data_row."""
        ok = _quiet(self.core.load_data_file, path, sheet, max(first_data_row - 1, 0))
        if not ok:
            raise ValueError(f"Could not read {os.path.basename(path)}")
        df = self.core.processed_data
        df.index = pd.RangeIndex(start=1, stop=len(df) + 1, name="Row")
        self.text_cells = self._numbers_with_text(df)
        self.core.raw_data = df.copy()
        self.core.processed_data = df
        self.variables = self.numeric_columns()
        _quiet(self.core.set_analysis_variables, self.variables)
        self.distributions = {}
        self.excluded = pd.DataFrame()
        self.duplicates_removed = self.outliers_removed = None
        self._log(f"Loaded {self.file_name}: {len(df)} rows, {len(df.columns)} columns")
        for col, n in self.text_cells.items():
            self._log(f"{col}: {n} text cell{'s' if n != 1 else ''} ignored (read as missing values)")

    def _numbers_with_text(self, df: pd.DataFrame) -> Dict[str, int]:
        """Turn measurement columns that contain a few text cells ("N/A", "--") into numbers.

        Read as text, such a column would drop out of the analysis list without a word.
        Station columns (serial number, result, time) are left alone. Returns the number
        of ignored text cells per converted column; df is changed in place."""
        station = {self.core.sn_col_name, self.core.judge_col_name, self.core.date_col_name}
        found = {}
        for col in df.columns:
            if col in station or pd.api.types.is_numeric_dtype(df[col]):
                continue
            cells = df[col].map(lambda v: v.strip() if isinstance(v, str) else v)
            filled = cells[cells.notna() & (cells.astype(str) != "")]
            if filled.empty:
                continue
            numbers = pd.to_numeric(filled, errors="coerce")
            ok = int(numbers.notna().sum())
            if ok and ok >= NUMERIC_SHARE * len(filled):
                df[col] = pd.to_numeric(cells, errors="coerce")
                found[col] = len(filled) - ok
        return found

    def numeric_columns(self) -> List[str]:
        return self.core.get_available_variables() if self.data is not None else []

    def has_duplicate_columns(self) -> bool:
        cols = set(self.data.columns) if self.data is not None else set()
        return {self.core.sn_col_name, self.core.judge_col_name, self.core.date_col_name} <= cols

    # -- variables ------------------------------------------------------------
    def set_variables(self, names: Sequence[str]) -> None:
        allowed = set(self.numeric_columns())
        self.variables = [n for n in self.numeric_columns() if n in set(names) and n in allowed]
        _quiet(self.core.set_analysis_variables, self.variables)

    def apply_preset(self, name: str, columns: Sequence[str]) -> List[str]:
        """Analysis variables from a saved preset; returns its columns that this data does not have."""
        available = set(self.numeric_columns())
        missing = [c for c in columns if c not in available]
        self.set_variables(columns)
        self._log(f"Preset {name}: {len(self.variables)} of {len(columns)} columns used"
                  + (f"; not in this data: {', '.join(missing)}" if missing else ""))
        return missing

    def set_included(self, name: str, included: bool) -> None:
        names = set(self.variables)
        (names.add if included else names.discard)(name)
        self.set_variables(names)

    # -- cleaning -------------------------------------------------------------
    def remove_duplicates(self) -> int:
        """AAB duplicate rule (first PASS among the first three tests). Returns rows removed."""
        if not self.has_duplicate_columns():
            missing = [c for c in (self.core.sn_col_name, self.core.judge_col_name, self.core.date_col_name)
                       if c not in self.data.columns]
            raise ValueError("Duplicate removal needs the columns " + ", ".join(missing))
        before = self.data.copy()
        df = self.data.copy()
        df["__row__"] = df.index
        self.core.processed_data = df
        ok, message = _quiet(self.core.exclude_duplicates)
        if not ok:
            self.core.processed_data = before
            raise ValueError(message)
        after = self.core.processed_data
        after.index = pd.Index(after["__row__"].astype(int), name="Row")
        self.core.processed_data = after.drop(columns="__row__")
        removed_rows = before.loc[~before.index.isin(self.core.processed_data.index)]
        self._add_excluded(removed_rows, "duplicate (AAB rule)")
        self.duplicates_removed = (self.duplicates_removed or 0) + len(removed_rows)
        self._log(f"Removed {len(removed_rows)} duplicate rows; {len(self.data)} rows remain")
        return len(removed_rows)

    def preview_outliers(self, tail: float, q: float) -> pd.DataFrame:
        """Rows the quantile-range rule would exclude, one line per row and column.

        Same rule and the same bounds function as PythonPCCore.exclude_outliers
        (JMP Quantile Range Outliers with JMP's quantile definition).
        """
        rows = []
        for col in self.variables:
            if col not in self.data.columns:
                continue
            values = self.data[col].dropna()
            if values.empty:
                continue
            lower, upper = quantile_range_bounds(values, tail, q)
            mask = (self.data[col] < lower) | (self.data[col] > upper)
            for row, value in self.data.loc[mask, col].items():
                rows.append({"Row": row, "Column": col, "Value": value, "Lower bound": lower, "Upper bound": upper})
        return pd.DataFrame(rows, columns=["Row", "Column", "Value", "Lower bound", "Upper bound"])

    def exclude_outliers(self, tail: float, q: float) -> int:
        preview = self.preview_outliers(tail, q)
        before = self.data.copy()
        _quiet(self.core.set_analysis_variables, self.variables)
        ok, message = _quiet(self.core.exclude_outliers, tail, q)
        if not ok:
            raise ValueError(message)
        removed = before.loc[~before.index.isin(self.data.index)]
        reasons = preview.groupby("Row")["Column"].apply(lambda c: ", ".join(sorted(set(c)))) if len(preview) else {}
        for row in removed.index:
            self._add_excluded(removed.loc[[row]], f"outlier in {reasons.get(row, '?')} (tail {tail}, Q {q})")
        self.outliers_removed = (self.outliers_removed or 0) + len(removed)
        self._log(f"Excluded {len(removed)} outlier rows (tail {tail}, Q {q}); {len(self.data)} rows remain")
        return len(removed)

    def _add_excluded(self, rows: pd.DataFrame, reason: str) -> None:
        if rows.empty:
            return
        rows = rows.copy()
        rows.insert(0, "Reason", reason)
        self.excluded = pd.concat([self.excluded, rows]) if len(self.excluded) else rows

    # -- spec limits ----------------------------------------------------------
    @property
    def limits(self) -> pd.DataFrame:
        if self.core.limits_data is None:
            self.core.limits_data = pd.DataFrame(columns=LIMIT_COLUMNS)
        return self.core.limits_data

    def load_limits(self, path: str) -> int:
        ok, message = _quiet(self.core.load_spec_limits, path)
        if not ok:
            raise ValueError(message)
        lim = self.core.limits_data
        if "Distribution" in lim.columns:
            for name, label in zip(lim["Variable"].astype(str), lim["Distribution"]):
                key = DIST_KEY.get(str(label).strip().lower()) if isinstance(label, str) and label.strip() else None
                self.set_distribution(name, key)
        self.core.limits_data = lim[[c for c in LIMIT_COLUMNS if c in lim.columns]].copy()
        self._log(f"Loaded spec limits for {len(lim)} variables from {os.path.basename(path)}")
        return len(lim)

    def spec(self, name: str) -> Tuple[Optional[float], Optional[float], Optional[float]]:
        rows = self.limits[self.limits["Variable"].astype(str) == str(name)]
        if rows.empty:
            return None, None, None
        r = rows.iloc[0]
        get = lambda k: None if k not in r.index or pd.isna(r[k]) else float(r[k])
        return get("LSL"), get("USL"), get("Target")

    @staticmethod
    def check_spec(lsl, usl, target) -> Optional[str]:
        """Error text for an invalid combination, None when it is fine."""
        if lsl is not None and usl is not None and not lsl < usl:
            return "LSL must be smaller than USL"
        if target is not None and lsl is not None and target < lsl:
            return "Target must not be below LSL"
        if target is not None and usl is not None and target > usl:
            return "Target must not be above USL"
        return None

    def set_spec(self, name: str, lsl=None, usl=None, target=None) -> None:
        error = self.check_spec(lsl, usl, target)
        if error:
            raise ValueError(error)
        limits = self.limits[self.limits["Variable"].astype(str) != str(name)].copy()
        if lsl is not None or usl is not None or target is not None:
            row = pd.DataFrame([{"Variable": name, "LSL": lsl, "USL": usl, "Target": target}])
            row = row.astype({"LSL": "float64", "USL": "float64", "Target": "float64"})
            limits = pd.concat([limits, row], ignore_index=True) if len(limits) else row
        self.core.limits_data = limits.reset_index(drop=True)
        self._log(f"Spec limits for {name}: LSL {lsl}, Target {target}, USL {usl}")

    def limits_rows(self) -> List[Tuple[str, Optional[float], Optional[float], Optional[float]]]:
        """(variable, LSL, USL, Target) for every numeric column that has at least one limit."""
        rows = []
        for name in self.numeric_columns():
            lsl, usl, target = self.spec(name)
            if lsl is not None or usl is not None or target is not None:
                rows.append((name, lsl, usl, target))
        return rows

    def specs_set(self) -> int:
        return sum(1 for v in self.variables if any(x is not None for x in self.spec(v)))

    # -- spec limits table ------------------------------------------------------
    SPEC_FIELDS = ("LSL", "Target", "USL")

    def spec_check(self, name: str) -> str:
        lsl, usl, target = self.spec(name)
        if lsl is None and usl is None:
            return "target only" if target is not None else "no limits"
        if lsl is None:
            return "one-sided (USL only)"
        if usl is None:
            return "one-sided (LSL only)"
        return "ok"

    def spec_rows(self, all_numeric: bool = False) -> List[dict]:
        names = self.numeric_columns() if all_numeric else self.variables
        rows = []
        for name in names:
            lsl, usl, target = self.spec(name)
            rows.append({"Variable": name, "LSL": lsl, "Target": target, "USL": usl,
                         "Distribution": self.distributions.get(name), "Check": self.spec_check(name)})
        return rows

    def set_spec_field(self, name: str, field: str, value: Optional[float]) -> None:
        """Change one of LSL / Target / USL, keeping the other two."""
        lsl, usl, target = self.spec(name)
        values = {"LSL": lsl, "USL": usl, "Target": target}
        if field not in values:
            raise KeyError(field)
        values[field] = value
        self.set_spec(name, values["LSL"], values["USL"], values["Target"])

    def clear_specs(self, names: Optional[Sequence[str]] = None) -> int:
        targets = list(names) if names is not None else list(self.limits["Variable"].astype(str))
        n = 0
        for name in targets:
            if any(v is not None for v in self.spec(name)):
                self.set_spec(name)
                n += 1
        return n

    @staticmethod
    def _cell_number(text) -> Optional[float]:
        if text is None:
            return None
        if isinstance(text, (int, float, np.number)):
            return None if pd.isna(text) else float(text)
        t = str(text).strip().replace(",", "")
        if t == "" or t.lower() in ("nan", "none", "-", "."):
            return None
        return float(t)

    def parse_pasted_limits(self, text: str) -> Tuple[List[dict], List[str]]:
        """Rows pasted from Excel -> [{Variable, LSL, Target, USL}], plus error lines.

        With a header row the columns are matched by name (Variable, LSL, Target,
        USL, in any order). Without one the order is Variable, LSL, Target, USL -
        the order of the spec limits table.
        """
        lines = [ln for ln in text.replace("\r\n", "\n").replace("\r", "\n").split("\n") if ln.strip()]
        if not lines:
            return [], ["Clipboard is empty"]
        cells = [ln.split("\t") for ln in lines]
        header = [c.strip().lower() for c in cells[0]]
        if "variable" in header:
            idx = {k: header.index(k.lower()) for k in ("Variable", "LSL", "Target", "USL") if k.lower() in header}
            body = cells[1:]
        else:
            idx = {k: i for i, k in enumerate(("Variable", "LSL", "Target", "USL"))}
            body = cells
        rows, errors = [], []
        for n, row in enumerate(body, start=1):
            get = lambda k: row[idx[k]] if k in idx and idx[k] < len(row) else None
            name = (get("Variable") or "").strip()
            if not name:
                continue
            try:
                rows.append({"Variable": name, "LSL": self._cell_number(get("LSL")),
                             "Target": self._cell_number(get("Target")), "USL": self._cell_number(get("USL"))})
            except ValueError:
                errors.append(f"{name}: limits must be numbers")
        return rows, errors

    def apply_limit_rows(self, rows: List[dict]) -> Tuple[int, List[str], List[str]]:
        """Set limits for rows naming a known numeric column.

        Returns (applied, names not found in the data, error lines)."""
        known = set(self.numeric_columns())
        applied, unknown, errors = 0, [], []
        for r in rows:
            name = str(r["Variable"])
            if name not in known:
                unknown.append(name)
                continue
            try:
                self.set_spec(name, r.get("LSL"), r.get("USL"), r.get("Target"))
                applied += 1
            except ValueError as e:
                errors.append(f"{name}: {e}")
        self._log(f"Pasted limits: {applied} applied" + (f", not in data: {', '.join(unknown)}" if unknown else "")
                  + (f", rejected: {'; '.join(errors)}" if errors else ""))
        return applied, unknown, errors

    def fill_down(self, start_name: str, field: str, values: List[str], names: Sequence[str]) -> Tuple[int, List[str]]:
        """Paste a single column of numbers into one field, from start_name downwards in names."""
        order = list(names)
        if start_name not in order:
            return 0, [f"{start_name} is not in the table"]
        applied, errors = 0, []
        for name, text in zip(order[order.index(start_name):], values):
            try:
                self.set_spec_field(name, field, self._cell_number(text))
                applied += 1
            except ValueError as e:
                errors.append(f"{name}: {e}")
        return applied, errors

    def save_limits(self, path: str) -> str:
        rows = []
        for r in self.spec_rows(all_numeric=True):
            if r["LSL"] is None and r["USL"] is None and r["Target"] is None and not r["Distribution"]:
                continue
            rows.append({"Variable": r["Variable"], "LSL": r["LSL"], "USL": r["USL"], "Target": r["Target"],
                         "Show Limits": 1, "Distribution": DIST_NAME.get(r["Distribution"], "")})
        df = pd.DataFrame(rows, columns=["Variable", "LSL", "USL", "Target", "Show Limits", "Distribution"])
        if path.lower().endswith((".xlsx", ".xls")):
            df.to_excel(path, index=False)
        else:
            df.to_csv(path, index=False)
        self._log(f"Saved spec limits for {len(df)} variables to {os.path.basename(path)}")
        return path

    # -- distributions & analysis --------------------------------------------
    def set_distribution(self, name: str, key: Optional[str]) -> None:
        if key:
            self.distributions[name] = key
        else:
            self.distributions.pop(name, None)

    def report_builder(self, goal: float = 1.33):
        """A function progress -> ReportModel working on a copy of the current state,
        so it can run in a background thread while the window stays usable."""
        if self.data is None or not self.variables:
            raise ValueError("Load data and choose at least one variable first")
        data, limits, variables = self.data.copy(), self.limits.copy(), list(self.variables)
        distributions = {k: v for k, v in self.distributions.items() if k in self.variables}
        return lambda progress=None: ReportModel(data, limits, variables, goal=goal,
                                                 distributions=distributions, progress=progress)

    def build_report(self, goal: float = 1.33) -> ReportModel:
        return self.report_builder(goal)()

    def export_data(self, path: str) -> str:
        df = self.data.copy()
        if path.lower().endswith((".xlsx", ".xls")):
            df.to_excel(path, index=True)
        else:
            df.to_csv(path, index=True)
        self._log(f"Exported {len(df)} rows to {os.path.basename(path)}")
        return path

    # -- status ---------------------------------------------------------------
    def steps(self) -> List[Step]:
        loaded = self.data is not None
        clean_bits = []
        if self.duplicates_removed is not None:
            clean_bits.append(f"-{self.duplicates_removed} duplicates")
        if self.outliers_removed is not None:
            clean_bits.append(f"-{self.outliers_removed} outliers")
        n_spec = self.specs_set() if loaded else 0
        return [
            Step("Data", loaded, f"{len(self.data)} rows · {len(self.data.columns)} columns" if loaded else "open a CSV or Excel file"),
            Step("Variables", loaded and bool(self.variables), f"{len(self.variables)} selected" if loaded else "-"),
            Step("Clean", bool(clean_bits), " · ".join(clean_bits) if clean_bits else "optional"),
            Step("Spec limits", n_spec > 0, f"{n_spec} / {len(self.variables)} set" if loaded else "-"),
            Step("Analyze", loaded and bool(self.variables), "ready" if loaded and self.variables else "-"),
        ]

    def _log(self, text: str) -> None:
        self.log.append(text)
