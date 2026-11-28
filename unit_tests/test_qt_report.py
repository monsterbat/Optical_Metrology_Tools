"""PySide6 capability report: model, window behaviour, export and hand-off.

Runs with the offscreen Qt platform, so no window appears.
"""

import copy
import json
import os
import re
import subprocess
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import pytest  # noqa: E402

pytest.importorskip("PySide6")
pytest.importorskip("pyqtgraph")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from openpyxl import load_workbook  # noqa: E402

from src.core import capability_engine as ce  # noqa: E402
from src.qt import launcher  # noqa: E402
from src.qt.report_model import ReportModel  # noqa: E402
from src.qt.report_window import CapabilityReportWindow, apply_theme  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def make_data(seed=42, n=240):
    rng = np.random.default_rng(seed)
    data = pd.DataFrame({
        "SerialNumber": [f"SN{i:04d}" for i in range(n)],
        "Center_Luminance": rng.lognormal(np.log(520), 0.05, n),
        "Uniformity_pct": 100 - rng.gamma(2.0, 2.2, n),
        "Contrast_Ratio": rng.normal(1500, 60, n),
        "Response_ms": 4 + rng.weibull(1.6, n) * 2.5,
    })
    limits = pd.DataFrame({"Variable": ["Center_Luminance", "Uniformity_pct", "Contrast_Ratio", "Response_ms"],
                           "LSL": [440, 88, 1250, None], "USL": [610, None, 1750, 16],
                           "Target": [520, None, 1500, None]})
    return data, limits


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture(scope="module")
def base_report():
    data, limits = make_data()
    return ReportModel(data, limits)  # fitting runs once per module


@pytest.fixture()
def window(qapp, base_report):
    colors = apply_theme(qapp, dark=False)
    w = CapabilityReportWindow(copy.deepcopy(base_report), colors, "demo.csv")
    w.show()
    qapp.processEvents()
    yield w
    w.close()


def test_model_matches_engine():
    data, limits = make_data()
    report = ReportModel(data, limits)
    assert report.names() == ["Center_Luminance", "Uniformity_pct", "Contrast_Ratio", "Response_ms"]
    for name, r in report.variables.items():
        x = data[name].to_numpy(float)
        row = limits[limits.Variable == name].iloc[0]
        lsl = None if pd.isna(row.LSL) else row.LSL
        usl = None if pd.isna(row.USL) else row.USL
        target = None if pd.isna(row.Target) else row.Target
        cap, best, fits = ce.analyze(x, lsl, usl, target)
        assert r.fit.key == best.key
        for k in ("ppk", "ppl", "ppu", "pp", "cpm", "cpk", "expected_outside", "observed_outside"):
            assert getattr(r.capability, k) == getattr(cap, k), (name, k)


def test_model_switch_distribution():
    data, limits = make_data()
    report = ReportModel(data, limits)
    r = report.select_distribution("Response_ms", "weibull")
    x = data["Response_ms"].to_numpy(float)
    assert r.capability.ppk == pytest.approx(ce.capability(x, ce.fit_weibull(x), None, 16, None).ppk)
    with pytest.raises(KeyError):
        report.select_distribution("Response_ms", "beta")  # not available for this data


def test_window_layout(window):
    assert window.summary_model.rowCount() == 4
    assert window.summary_model.columnCount() == len(ReportModel.SUMMARY_COLUMNS)
    assert set(window.detail_sections) == set(window.report.names())
    outline_names = {window.outline_items[k].text(0) for k in window.report.names()}
    assert outline_names == set(window.report.names())
    # summary keeps the data's column order until the user sorts
    first = window.summary_proxy.index(0, 0).data()
    assert first == "Center_Luminance"


def test_summary_values_are_the_engine_values(window):
    cols = ReportModel.SUMMARY_COLUMNS
    for i, row in enumerate(window.summary_model.rows):
        name = row[0]
        cap = window.report.variables[name].capability
        shown = window.summary_model.index(i, cols.index("Ppk")).data()
        assert shown == f"{cap.ppk:.3f}"
        assert window.summary_model.index(i, cols.index("Expected % Outside")).data() == f"{cap.expected_outside:.4f}"


def test_click_compare_row_switches_distribution(window, qapp):
    name = "Response_ms"
    table = window.compare_tables[name]
    current = window.report.variables[name].selected
    target_row = next(i for i in range(table.rowCount()) if table.item(i, 1).data(Qt.ItemDataRole.UserRole) != current)
    new_key = table.item(target_row, 1).data(Qt.ItemDataRole.UserRole)
    table.cellClicked.emit(target_row, 1)
    qapp.processEvents()
    r = window.report.variables[name]
    assert r.selected == new_key
    expected = r.capability_for(new_key)
    row = next(i for i, rr in enumerate(window.summary_model.rows) if rr[0] == name)
    assert window.summary_model.rows[row][1] == r.distribution_label
    assert window.summary_model.rows[row][8] == expected.ppk
    assert r.fit.name in window.detail_sections[name].toggle.text()
    new_table = window.compare_tables[name]  # rebuilt: the check icon moved to the new row
    marked = [i for i in range(new_table.rowCount()) if not new_table.item(i, 0).icon().isNull()]
    assert [new_table.item(i, 1).data(Qt.ItemDataRole.UserRole) for i in marked] == [new_key]


def test_goal_changes_highlight_and_plot(window, qapp):
    cols = ReportModel.SUMMARY_COLUMNS
    i = next(k for k, rr in enumerate(window.summary_model.rows) if rr[0] == "Center_Luminance")
    ppk = window.summary_model.rows[i][cols.index("Ppk")]
    window.set_goal(1.00)
    low_at_100 = window.summary_model.index(i, cols.index("Ppk")).data(Qt.ItemDataRole.ForegroundRole)
    window.set_goal(1.67)
    low_at_167 = window.summary_model.index(i, cols.index("Ppk")).data(Qt.ItemDataRole.ForegroundRole)
    assert (low_at_100 is not None) == (ppk < 1.00)
    assert (low_at_167 is not None) == (ppk < 1.67)
    assert window.index_goal_line.value() == pytest.approx(1.67)
    assert window.goal_box.currentData() == 1.67


def test_sections_collapse_and_outline_scrolls(window, qapp):
    sec = window.detail_sections["Contrast_Ratio"]
    sec.set_expanded(False)
    assert not sec.body.isVisible()
    window.scroll_to("Response_ms")
    qapp.processEvents()
    assert window.scroll.verticalScrollBar().value() > 0
    window.scroll_to("Contrast_Ratio")
    assert sec.body.isVisible()


def test_export_excel_matches_screen(window, tmp_path):
    out = window.export_excel(str(tmp_path / "report.xlsx"))
    wb = load_workbook(out)
    headers = [c.value for c in wb["Process_Capability"][1]]
    rows = {r[0]: dict(zip(headers, r)) for r in wb["Process_Capability"].iter_rows(min_row=2, values_only=True)}
    for name, r in window.report.variables.items():
        assert rows[name]["PPK"] == pytest.approx(r.capability.ppk)
        assert rows[name]["Best_Distribution"] == r.distribution_label


def test_copy_summary_puts_tsv_on_clipboard(window):
    window.copy_summary()
    text = QGuiApplication.clipboard().text()
    assert text.splitlines()[0].split("\t")[:2] == ["Process", "Distribution"]
    assert len(text.splitlines()) == 1 + len(window.report.names())


def test_dark_theme_builds(qapp, base_report):
    colors = apply_theme(qapp, dark=True)
    w = CapabilityReportWindow(copy.deepcopy(base_report), colors)
    assert QColor(colors["base"]).lightness() < 80
    w.close()
    apply_theme(qapp, dark=False)


def test_handoff_files_and_command(tmp_path, monkeypatch):
    data, limits = make_data()
    folder, data_csv, limits_csv = launcher.write_handoff(data, limits, ["Contrast_Ratio", "Response_ms"])
    back = pd.read_csv(data_csv)
    assert list(back.columns) == ["Contrast_Ratio", "Response_ms"]
    assert np.allclose(back["Contrast_Ratio"], data["Contrast_Ratio"])  # same rows, same order
    cmd = launcher.build_command(data_csv, limits_csv, ["Contrast_Ratio", "Response_ms"], "demo.csv")
    assert cmd[1].endswith(os.path.join("app", "main_report.py"))
    assert "--delete-inputs" in cmd and "--limits" in cmd
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    out = subprocess.run(cmd + ["--selftest"], capture_output=True, text=True, env=env, cwd=ROOT, timeout=300)
    assert out.returncode == 0, out.stderr
    result = json.loads(out.stdout.strip().splitlines()[-1])
    assert result["processes"] == ["Contrast_Ratio", "Response_ms"]
    assert not os.path.exists(data_csv) and not os.path.exists(folder)  # hand-off files removed


def test_old_window_button_uses_new_report(monkeypatch):
    calls = []
    monkeypatch.setattr(launcher, "qt_available", lambda: True)
    monkeypatch.setattr(launcher, "launch_report", lambda *a, **k: calls.append((a, k)))
    from src.ui.python_pc_ui import PythonPCUI
    ui = PythonPCUI.__new__(PythonPCUI)
    data, limits = make_data()

    class Core:
        processed_data, limits_data, file_name = data, limits, "demo.csv"

        def get_analysis_variables(self):
            return ["Contrast_Ratio"]

    ui.core = Core()
    logged = []
    ui.log_status = logged.append
    ui.calculate_process_capability()
    assert calls and calls[0][0][2] == ["Contrast_Ratio"]
    assert any("new window" in m for m in logged)


EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿⭐✅❌⏰-⏿]")


def test_new_ui_has_no_emoji():
    files = [os.path.join(ROOT, "src", "qt", f) for f in os.listdir(os.path.join(ROOT, "src", "qt")) if f.endswith(".py")]
    files.append(os.path.join(ROOT, "app", "main_report.py"))
    for path in files:
        text = open(path, encoding="utf-8").read()
        assert not EMOJI.search(text), path
