"""State behind the capability report window, free of any Qt code.

One ``ReportModel`` holds, for every analysed variable, all fitted
distributions (sorted by AICc), the distribution currently selected and the
capability computed from exactly that fit. The window only reads from here,
so everything the user sees can be tested without opening a window.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence

import numpy as np
import pandas as pd

from src.core import capability_engine as ce
from src.io import jmp_bridge

PPK_GOALS = (1.00, 1.33, 1.67)


class ReportCancelled(Exception):
    """Raised when the progress callback asks to stop."""
DEFAULT_GOAL = 1.33


@dataclass
class VariableReport:
    name: str
    values: np.ndarray
    lsl: Optional[float]
    usl: Optional[float]
    target: Optional[float]
    fits: List[ce.FitResult]
    selected: str
    capability: ce.Capability = field(init=False)

    def __post_init__(self):
        self.capability = ce.capability(self.values, self.fit, self.lsl, self.usl, self.target)

    @property
    def fit(self) -> ce.FitResult:
        return next(f for f in self.fits if f.key == self.selected)

    @property
    def best(self) -> ce.FitResult:
        return self.fits[0]

    @property
    def distribution_label(self) -> str:
        f = self.fit
        return f.name + (" (approx.)" if f.approximate else "")

    def capability_for(self, key: str) -> ce.Capability:
        f = next(f for f in self.fits if f.key == key)
        return ce.capability(self.values, f, self.lsl, self.usl, self.target)


def _limit(row: pd.Series, column: str) -> Optional[float]:
    if column not in row.index:
        return None
    value = row[column]
    return None if pd.isna(value) else float(value)


def spec_for(limits: Optional[pd.DataFrame], variable: str):
    """(LSL, USL, Target) for a variable from a limits table with a Variable column."""
    if limits is None or "Variable" not in limits.columns:
        return None, None, None
    rows = limits[limits["Variable"].astype(str) == str(variable)]
    if rows.empty:
        return None, None, None
    row = rows.iloc[0]
    return _limit(row, "LSL"), _limit(row, "USL"), _limit(row, "Target")


class ReportModel:
    """All variables of one capability report."""

    def __init__(self, data: pd.DataFrame, limits: Optional[pd.DataFrame] = None,
                 variables: Optional[Sequence[str]] = None, jmp_version: int = 19,
                 goal: float = DEFAULT_GOAL, distributions: Optional[Dict[str, str]] = None,
                 progress: Optional[Callable[[int, int, str], bool]] = None):
        """distributions: optional {variable: distribution key}; others use Best Fit.
        A requested distribution that cannot be fitted to the data falls back to
        Best Fit and is listed in ``fallbacks``.
        progress(i, total, name) is called before each variable; returning False stops
        the work with ReportCancelled (used by the window to show progress and cancel)."""
        self.jmp_version = jmp_version
        self.goal = goal
        self.skipped: Dict[str, str] = {}
        self.fallbacks: Dict[str, str] = {}
        wanted = distributions or {}
        self.variables: Dict[str, VariableReport] = {}
        names = list(variables) if variables else [c for c in data.columns if pd.api.types.is_numeric_dtype(data[c])]
        for i, name in enumerate(names):
            if progress is not None and progress(i, len(names), name) is False:
                raise ReportCancelled()
            if name not in data.columns:
                self.skipped[name] = "column not found"
                continue
            values = pd.to_numeric(data[name], errors="coerce").dropna().to_numpy(dtype=float)  # row order kept
            if len(values) < 3:
                self.skipped[name] = "fewer than 3 values"
                continue
            fits = ce.best_fit(values, jmp_version=jmp_version)
            if not fits:
                self.skipped[name] = "no distribution could be fitted"
                continue
            lsl, usl, target = spec_for(limits, name)
            chosen = fits[0].key
            want = wanted.get(name)
            if want:
                if want in {f.key for f in fits}:
                    chosen = want
                else:
                    self.fallbacks[name] = want
            self.variables[name] = VariableReport(name, values, lsl, usl, target, fits, chosen)
        # analysed columns in file row order, for running the same analysis in JMP
        self.data = data.loc[:, list(self.variables)].copy()

    def names(self) -> List[str]:
        return list(self.variables)

    # -- JMP ---------------------------------------------------------------
    def jmp_variables(self) -> List[jmp_bridge.VariableSpec]:
        """One spec per variable with the distribution selected here, so JMP fits the same one."""
        return [jmp_bridge.VariableSpec(name=n, distribution=r.selected, lsl=r.lsl, usl=r.usl, target=r.target)
                for n, r in self.variables.items()]

    def jmp_distributions(self) -> Dict[str, str]:
        return {n: r.selected for n, r in self.variables.items()}

    def compare_with_jmp(self, tables: Sequence[pd.DataFrame]) -> pd.DataFrame:
        return jmp_bridge.compare({n: r.capability.as_dict() for n, r in self.variables.items()}, tables)

    def select_distribution(self, variable: str, key: str) -> VariableReport:
        report = self.variables[variable]
        if key not in {f.key for f in report.fits}:
            raise KeyError(f"{key} was not fitted for {variable}")
        report.selected = key
        report.capability = report.capability_for(key)
        return report

    def is_below_goal(self, variable: str) -> bool:
        ppk = self.variables[variable].capability.ppk
        return ppk is not None and ppk < self.goal

    SUMMARY_COLUMNS = ("Process", "Distribution", "LSL", "Target", "USL", "N", "Mean", "Std Dev",
                       "Ppk", "Cpk", "Expected % Outside", "Observed % Outside")

    def summary_rows(self) -> List[list]:
        rows = []
        for name, r in self.variables.items():
            c = r.capability
            rows.append([name, r.distribution_label, r.lsl, r.target, r.usl, c.n, c.mean, c.std,
                         c.ppk, c.cpk, c.expected_outside, c.observed_outside])
        return rows

    def summary_tsv(self) -> str:
        def cell(v):
            if v is None:
                return ""
            if isinstance(v, float):
                return f"{v:.6g}"
            return str(v)
        lines = ["\t".join(self.SUMMARY_COLUMNS)]
        lines += ["\t".join(cell(v) for v in row) for row in self.summary_rows()]
        return "\n".join(lines)

    def excel_results(self) -> Dict[str, Dict]:
        """Rows in the shape ProcessCapabilityCalculator.generate_excel_report expects."""
        from src.core.pc_calculator import CAPABILITY_FIELDS
        out = {}
        for name, r in self.variables.items():
            c = r.capability
            row = {k: getattr(c, k) for k in CAPABILITY_FIELDS}
            row.update({
                "sample_count": c.n, "sample_mean": c.mean, "sample_std": c.std,
                "best_distribution": r.distribution_label,
                "distribution_parameters": r.fit.params_text(),
                "best_aicc": r.fit.aicc,
                "lsl": r.lsl, "usl": r.usl, "target": r.target,
                "all_distributions": {f.name + (" (approx.)" if f.approximate else ""): f.aicc for f in r.fits},
            })
            out[name] = row
        return out
