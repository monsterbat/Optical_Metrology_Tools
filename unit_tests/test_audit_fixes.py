"""Fixes from the 2026-11-30 audit: text cells in number columns, JMP quantiles for outliers,
no files written next to the data by the new window, and the report built in the background."""

import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import pytest  # noqa: E402

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication  # noqa: E402

from src.core.data_processor import PythonPCCore, quantile_range_bounds  # noqa: E402
from src.qt.main_window import MainWindow  # noqa: E402
from src.qt.report_model import ReportCancelled  # noqa: E402
from src.qt.theme import apply_theme  # noqa: E402
from src.qt.workspace_model import WorkspaceModel  # noqa: E402
from unit_tests.test_qt_main import VARS, write_station  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def test_text_cells_do_not_hide_a_measurement_column(tmp_path):
    rng = np.random.default_rng(1)
    values = [f"{v:.3f}" for v in rng.normal(10, 1, 49)] + ["--"]  # pandas already reads "N/A" as missing
    pd.DataFrame({"Luminance": values, "Note": ["ok"] * 45 + ["1", "2", "3", "4", "5"],
                  "Width": rng.normal(3, 0.1, 50)}).to_csv(tmp_path / "d.csv", index=False)
    m = WorkspaceModel()
    m.load(str(tmp_path / "d.csv"))
    assert "Luminance" in m.numeric_columns() and "Luminance" in m.variables
    assert m.text_cells == {"Luminance": 1}
    assert m.data["Luminance"].isna().sum() == 1 and m.data["Luminance"].notna().sum() == 49
    assert "Note" not in m.numeric_columns()  # mostly text stays text
    assert any("1 text cell ignored" in line for line in m.log)
    report = m.build_report()
    assert report.variables["Luminance"].capability.n == 49


def test_outlier_bounds_use_jmp_quantiles():
    # JMP help, Statistical Details for Quantiles: with 15 values the 90th quantile is 0.6*y14 + 0.4*y15
    y = np.arange(1, 16, dtype=float) ** 1.5
    lo, hi = quantile_range_bounds(y, 0.1, 0.0)
    assert hi == pytest.approx(0.6 * y[13] + 0.4 * y[14])
    assert lo == pytest.approx(0.4 * y[0] + 0.6 * y[1])  # rank (n+1)p = 1.6
    lo3, hi3 = quantile_range_bounds(y, 0.1, 3.0)
    assert hi3 - hi == pytest.approx(3 * (hi - lo)) and lo - lo3 == pytest.approx(3 * (hi - lo))
    assert quantile_range_bounds([1, 2, 3], 0.01, 0) == (1.0, 3.0)  # clamped to min and max


def test_core_and_preview_flag_the_same_rows(tmp_path):
    path, _l, _df = write_station(str(tmp_path))
    m = WorkspaceModel()
    m.load(path)
    preview = set(m.preview_outliers(0.1, 3.0)["Row"])
    m.exclude_outliers(0.1, 3.0)
    assert set(m.excluded["Reason"].index) == preview and preview


def test_new_window_writes_no_files_next_to_the_data(tmp_path):
    path, _l, _df = write_station(str(tmp_path))
    before = set(os.listdir(tmp_path))
    m = WorkspaceModel()
    m.load(path)
    assert m.remove_duplicates() > 0 and m.exclude_outliers(0.1, 3.0) > 0
    assert set(os.listdir(tmp_path)) == before
    core = PythonPCCore()  # the classic window keeps saving them
    assert core.save_excluded_files is True


def _wait(qapp, cond, seconds=120):
    end = time.time() + seconds
    while not cond() and time.time() < end:
        qapp.processEvents()
        time.sleep(0.01)
    assert cond()


def test_report_builds_in_the_background(qapp, tmp_path):
    path, lpath, _df = write_station(str(tmp_path))
    w = MainWindow(apply_theme(qapp, dark=False))
    w.open_path(path)
    w.load_limits_path(lpath)
    assert w.run_capability() is None  # returns at once; the window stays usable
    assert w.report_job is not None and not w.act_pc.isEnabled()
    seen = []
    w.report_job.progressed.connect(lambda i, n, name: seen.append(name))
    _wait(qapp, lambda: w.report_job is None)
    assert len(w.report_windows) == 1 and w.act_pc.isEnabled()
    assert set(w.report_windows[0].report.names()) == set(VARS)
    for r in w.report_windows:
        r.close()
    w.close()


def test_report_can_be_cancelled(qapp, tmp_path):
    path, _l, _df = write_station(str(tmp_path))
    w = MainWindow(apply_theme(qapp, dark=False))
    w.open_path(path)
    w.run_capability()
    w._cancel_report()
    _wait(qapp, lambda: w.report_job is None)
    assert w.report_windows == [] and "cancelled" in w.statusBar().currentMessage()
    w.close()


def test_progress_callback_stops_the_model(tmp_path):
    path, _l, _df = write_station(str(tmp_path))
    m = WorkspaceModel()
    m.load(path)
    calls = []
    with pytest.raises(ReportCancelled):
        m.report_builder()(lambda i, n, name: calls.append(name) or i < 1)
    assert calls == m.variables[:2]
