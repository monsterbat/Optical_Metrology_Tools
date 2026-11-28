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

from src.core.data_processor import PythonPCCore
from src.qt.report_model import ReportModel

LIMIT_COLUMNS = ["Variable", "LSL", "USL", "Target"]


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
        self.variables: List[str] = []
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
        self.core.raw_data = df.copy()
        self.core.processed_data = df
        self.variables = self.numeric_columns()
        _quiet(self.core.set_analysis_variables, self.variables)
        self.distributions = {}
        self.excluded = pd.DataFrame()
        self.duplicates_removed = self.outliers_removed = None
        self._log(f"Loaded {self.file_name}: {len(df)} rows, {len(df.columns)} columns")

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

    def set_included(self, name: str, included: bool) -> None:
        names = set(self.variables)
        (names.add if included else names.discard)(name)
        self.set_variables(names)

    # -- cleaning -------------------------------------------------------------
    def remove_duplicates(self) -> int:
        """AAB duplicate rule (keeps PASS, then the newest). Returns rows removed."""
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

        Same rule as PythonPCCore.exclude_outliers: outside
        [Q_tail - q*(Q_(1-tail) - Q_tail), Q_(1-tail) + q*(Q_(1-tail) - Q_tail)].
        """
        rows = []
        for col in self.variables:
            if col not in self.data.columns:
                continue
            values = self.data[col].dropna()
            if values.empty:
                continue
            lo_q, hi_q = values.quantile(tail), values.quantile(1 - tail)
            iqr = hi_q - lo_q
            lower, upper = lo_q - q * iqr, hi_q + q * iqr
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
        self._log(f"Loaded spec limits for {len(self.core.limits_data)} variables from {os.path.basename(path)}")
        return len(self.core.limits_data)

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

    def specs_set(self) -> int:
        return sum(1 for v in self.variables if any(x is not None for x in self.spec(v)))

    # -- distributions & analysis --------------------------------------------
    def set_distribution(self, name: str, key: Optional[str]) -> None:
        if key:
            self.distributions[name] = key
        else:
            self.distributions.pop(name, None)

    def build_report(self, goal: float = 1.33) -> ReportModel:
        if self.data is None or not self.variables:
            raise ValueError("Load data and choose at least one variable first")
        return ReportModel(self.data, self.limits, self.variables, goal=goal,
                           distributions={k: v for k, v in self.distributions.items() if k in self.variables})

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
