"""The capability report and the Excel report use one fitted distribution per variable.

ReportModel is what the report window shows (no Qt needed): the distribution
ranked first is the one selected, switching distributions reuses the fit that
was ranked, and the Excel report carries the same numbers.
"""

import copy

import numpy as np
import pandas as pd
import pytest
from openpyxl import load_workbook

from src.core import capability_engine as ce
from src.core.pc_calculator import ProcessCapabilityCalculator
from src.qt.report_model import ReportModel

RNG = np.random.default_rng(20261127)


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
    return ReportModel(df, limits)  # fitting runs once per module


@pytest.fixture()
def report(_computed):
    return copy.deepcopy(_computed)


def test_best_fit_is_first_and_matches_engine(report):
    for name, r in report.variables.items():
        aiccs = [f.aicc for f in r.fits]
        assert aiccs == sorted(aiccs)
        assert r.selected == r.fits[0].key
        engine = ce.best_fit(report.data[name].dropna().to_numpy())
        assert r.selected == engine[0].key


@pytest.mark.parametrize("key", ["gamma", "weibull", "exponential", "lognormal"])
def test_switching_distribution_uses_the_fit_that_was_ranked(report, key):
    r = report.select_distribution("A_shifted", key)
    fitted = next(f for f in r.fits if f.key == key)
    lsl, usl = 2.05, 3.6
    p_lo, p_mid, p_hi = (float(fitted.ppf(p)) for p in (ce.P_LO, ce.P_MID, ce.P_HI))
    assert r.capability.ppk == pytest.approx(min((usl - p_mid) / (p_hi - p_mid), (p_mid - lsl) / (p_mid - p_lo)))
    assert r.capability.expected_outside == pytest.approx(100 * (float(fitted.cdf(lsl)) + float(fitted.sf(usl))))
    assert r.fit is fitted


def test_gamma_ppk_does_not_use_a_shifted_refit(report):
    data = report.data["A_shifted"].dropna().to_numpy()
    r = report.select_distribution("A_shifted", "gamma")
    two_param = ce.fit_gamma(data)
    assert two_param.params == r.fit.params
    assert r.capability.ppk == pytest.approx(ce.capability(data, two_param, 2.05, 3.6).ppk)


def test_negative_ppk_reaches_the_table(report):
    report.select_distribution("C_normal_off", "normal")
    row = next(r for r in report.summary_rows() if r[0] == "C_normal_off")
    ppk = row[ReportModel.SUMMARY_COLUMNS.index("Ppk")]
    assert ppk < 0
    line = next(ln for ln in report.summary_tsv().splitlines() if ln.startswith("C_normal_off"))
    assert line.split("\t")[ReportModel.SUMMARY_COLUMNS.index("Ppk")].startswith("-")


def test_cpk_only_for_normal(report):
    report.select_distribution("C_normal_off", "normal")
    report.select_distribution("B_lognormal", "lognormal")
    rows = {r[0]: r for r in report.summary_rows()}
    cpk = ReportModel.SUMMARY_COLUMNS.index("Cpk")
    assert rows["C_normal_off"][cpk] is not None
    assert rows["B_lognormal"][cpk] is None  # no within indices for non-normal, as in JMP


def test_excel_report_has_jmp_columns(report, tmp_path):
    out = ProcessCapabilityCalculator().generate_excel_report(report.excel_results(), str(tmp_path / "report.xlsx"))
    wb = load_workbook(out)
    headers = [c.value for c in wb["Process_Capability"][1]]
    for col in ("PPK", "PPL", "PPU", "PP", "CPM", "CPK", "Expected_%_Outside", "Observed_%_Outside", "AICc"):
        assert col in headers
    assert "AICc_Comparison" in wb.sheetnames
    ppk_col = headers.index("PPK")
    values = {row[0].value: row[ppk_col].value for row in wb["Process_Capability"].iter_rows(min_row=2)}
    for name, r in report.variables.items():
        assert values[name] == pytest.approx(r.capability.ppk)


def test_pc_calculator_capability_path_uses_engine():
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
