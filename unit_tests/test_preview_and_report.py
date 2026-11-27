"""The preview dialog and the Excel report use one fitted distribution per variable.

These tests drive PCPreviewDialog without opening a window: the calculation
methods only need a core object with the processed data and a stand-in for
the Treeview.
"""

import copy

import numpy as np
import pandas as pd
import pytest
from openpyxl import load_workbook

from src.core import capability_engine as ce
from src.ui.pc_preview_dialog import PCPreviewDialog

RNG = np.random.default_rng(20261127)


class FakeCore:
    def __init__(self, df):
        self.processed_data = df
        self.file_name = "sample.csv"
        self.file_path = None

    def get_analysis_variables(self):
        return list(self.processed_data.columns)


class FakeTree:
    def __init__(self):
        self.rows = []

    def get_children(self):
        return list(range(len(self.rows)))

    def delete(self, item):
        pass

    def insert(self, parent, index, values):
        self.rows.append(values)
        return len(self.rows) - 1


@pytest.fixture(scope="module")
def _computed():
    df = pd.DataFrame({
        "A_shifted": 2.0 + RNG.gamma(3.0, 0.15, 200),
        "B_lognormal": RNG.lognormal(0.0, 0.35, 200),
        "C_normal_off": RNG.normal(10.0, 1.0, 200),
    })
    limits = pd.DataFrame({
        "Variable": ["A_shifted", "B_lognormal", "C_normal_off"],
        "LSL": [2.05, 0.4, 4.0],
        "Target": [2.5, 1.0, 7.0],
        "USL": [3.6, 2.6, 9.5],
    })
    d = PCPreviewDialog(None, FakeCore(df), limits)
    d._calculate_initial_results()
    return d


@pytest.fixture()
def dialog(_computed):
    """Fresh view of the fitted dialog; fitting runs once per module."""
    d = copy.copy(_computed)
    d.pc_results = dict(_computed.pc_results)
    d.core = FakeCore(_computed.core.processed_data)
    d.tree = None
    return d


def test_best_fit_is_first_and_matches_engine(dialog):
    for variable, entries in dialog.aicc_results.items():
        aiccs = [e["aicc"] for e in entries.values()]
        assert aiccs == sorted(aiccs)
        assert dialog.current_selections[variable] == next(iter(entries))
        engine = ce.best_fit(dialog.core.processed_data[variable].dropna().to_numpy())
        assert next(iter(entries)) == engine[0].key


@pytest.mark.parametrize("key", ["gamma", "weibull", "exponential", "lognormal"])
def test_switching_distribution_uses_the_fit_that_was_ranked(dialog, key):
    variable = "A_shifted"
    data = dialog.core.processed_data[variable].dropna()
    result = dialog._calculate_pc_for_variable(variable, data, key)
    fitted = dialog.aicc_results[variable][key]["fit"]
    lsl, usl = 2.05, 3.6
    p_lo, p_mid, p_hi = (float(fitted.ppf(p)) for p in (ce.P_LO, ce.P_MID, ce.P_HI))
    assert result["ppk"] == pytest.approx(min((usl - p_mid) / (p_hi - p_mid), (p_mid - lsl) / (p_mid - p_lo)))
    assert result["expected_outside"] == pytest.approx(100 * (float(fitted.cdf(lsl)) + float(fitted.sf(usl))))
    assert result["aicc"] == pytest.approx(fitted.aicc)


def test_gamma_ppk_no_longer_uses_a_shifted_refit(dialog):
    data = dialog.core.processed_data["A_shifted"].dropna()
    result = dialog._calculate_pc_for_variable("A_shifted", data, "gamma")
    two_param = ce.fit_gamma(data.to_numpy())
    assert two_param.params == dialog.aicc_results["A_shifted"]["gamma"]["fit"].params
    assert result["ppk"] == pytest.approx(ce.capability(data.to_numpy(), two_param, 2.05, 3.6).ppk)


def test_negative_ppk_reaches_the_table(dialog):
    data = dialog.core.processed_data["C_normal_off"].dropna()
    result = dialog._calculate_pc_for_variable("C_normal_off", data, "normal")
    assert result["ppk"] < 0
    dialog.tree = FakeTree()
    dialog.pc_results = {"C_normal_off": result}
    dialog._populate_tree()
    row = dialog.tree.rows[0]
    assert row[7].startswith("-") and float(row[7]) == pytest.approx(result["ppk"], abs=5e-4)


def test_table_columns_and_cpk_only_for_normal(dialog):
    dialog.tree = FakeTree()
    dialog.pc_results["C_normal_off"] = dialog._calculate_pc_for_variable(
        "C_normal_off", dialog.core.processed_data["C_normal_off"].dropna(), "normal")
    dialog.pc_results["B_lognormal"] = dialog._calculate_pc_for_variable(
        "B_lognormal", dialog.core.processed_data["B_lognormal"].dropna(), "lognormal")
    dialog._populate_tree()
    rows = {r[0]: r for r in dialog.tree.rows}
    assert len(rows["C_normal_off"]) == 15
    assert rows["C_normal_off"][12] != "-"   # Cpk for Normal
    assert rows["B_lognormal"][12] == "-"    # no within indices for non-normal


def test_excel_report_has_jmp_columns(dialog, tmp_path):
    out = dialog.calculator.generate_excel_report(
        {v: {**{k: r.get(k) for k in ("ppk", "ppl", "ppu", "pp", "cpm", "cpk", "expected_outside", "observed_outside")},
             "best_distribution": r["distribution"], "all_distributions": r["all_aicc"], "best_aicc": r["aicc"],
             "sample_count": r["n_samples"], "lsl": r["lsl"], "usl": r["usl"], "target": r["target"]}
         for v, r in dialog.pc_results.items()},
        str(tmp_path / "report.xlsx"))
    wb = load_workbook(out)
    headers = [c.value for c in wb["Process_Capability"][1]]
    for col in ("PPK", "PPL", "PPU", "PP", "CPM", "CPK", "Expected_%_Outside", "Observed_%_Outside", "AICc"):
        assert col in headers
    assert "AICc_Comparison" in wb.sheetnames
    ppk_col = headers.index("PPK")
    values = {row[0].value: row[ppk_col].value for row in wb["Process_Capability"].iter_rows(min_row=2)}
    for variable, r in dialog.pc_results.items():
        assert values[variable] == pytest.approx(r["ppk"])


def test_excel_report_from_preview_results(dialog, tmp_path):
    dialog.core.file_path = str(tmp_path / "sample.csv")
    out = dialog.calculator.generate_excel_report_from_results(dialog.pc_results, "sample.csv", dialog.core.file_path)
    wb = load_workbook(out)
    headers = [c.value for c in wb["Process_Capability"][1]]
    row = next(wb["Process_Capability"].iter_rows(min_row=2, values_only=True))
    rec = dict(zip(headers, row))
    first = next(iter(dialog.pc_results.values()))
    assert rec["Best_Distribution"] == first["distribution"]
    assert rec["PPK"] == pytest.approx(first["ppk"])
    assert rec["Expected_%_Outside"] == pytest.approx(first["expected_outside"])
    best_rows = [r for r in wb["AICc_Comparison"].iter_rows(min_row=2, values_only=True) if r[3]]
    assert len(best_rows) == len(dialog.pc_results)


def test_pc_calculator_capability_path_uses_engine():
    from src.core.pc_calculator import ProcessCapabilityCalculator
    x = RNG.lognormal(0.0, 0.35, 200)
    df = pd.DataFrame({"B": x})
    limits = pd.DataFrame({"Variable": ["B"], "LSL": [0.4], "USL": [2.6], "Target": [1.0]})
    res = ProcessCapabilityCalculator().calculate_process_capability(df, ["B"], limits)["B"]
    best = ce.best_fit(x)[0]
    assert res["best_distribution"] == best.name
    assert res["ppk"] == pytest.approx(ce.capability(x, best, 0.4, 2.6, 1.0).ppk)


def test_aicc_calculator_wrapper_ranks_like_engine():
    from src.core.distribution_fitter import AICcCalculator
    x = RNG.gamma(4.0, 0.3, 150)
    ranked = AICcCalculator().calculate_all_distributions(x, "x")
    values = list(ranked.values())
    assert values == sorted(values)
    assert not any("Notebook" in name for name in ranked)
