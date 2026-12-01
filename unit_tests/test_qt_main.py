"""PySide6 main window and its workspace model (offscreen Qt platform)."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import pytest  # noqa: E402

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication  # noqa: E402

from src.core import capability_engine as ce  # noqa: E402
from src.core.data_processor import PythonPCCore  # noqa: E402
from src.qt.main_window import DIST_CHOICES, MainWindow, OutlierDialog, VariablesDialog  # noqa: E402
from src.qt.theme import apply_theme  # noqa: E402
from src.qt.workspace_model import WorkspaceModel  # noqa: E402

VARS = ["Center_Luminance", "Uniformity_pct", "Contrast_Ratio", "Response_ms"]
_CORE = PythonPCCore()
SN, JUDGE, TIME = _CORE.sn_col_name, _CORE.judge_col_name, _CORE.date_col_name  # station columns the AAB rule needs


def write_station(folder, n=120, dupes=8, seed=3):
    rng = np.random.default_rng(seed)
    sn = [f"SN{i:04d}" for i in range(n)]
    df = pd.DataFrame({SN: sn + sn[:dupes], JUDGE: ["PASS"] * n + ["FAIL"] * dupes,
                       TIME: [f"20260301-{8 + i // 60:02d}{i % 60:02d}00" for i in range(n + dupes)]})
    df["Center_Luminance"] = rng.lognormal(np.log(520), 0.05, n + dupes)
    df["Uniformity_pct"] = 100 - rng.gamma(2.0, 2.2, n + dupes)
    df["Contrast_Ratio"] = rng.normal(1500, 60, n + dupes)
    df.loc[5, "Contrast_Ratio"] = 9000.0  # one clear outlier
    df["Response_ms"] = 4 + rng.weibull(1.6, n + dupes) * 2.5
    path = os.path.join(folder, "station.csv")
    df.to_csv(path, index=False)
    limits = pd.DataFrame({"Variable": VARS, "LSL": [440, 88, 1250, None], "USL": [610, None, 1750, 16],
                           "Target": [520, None, 1500, None]})
    lpath = os.path.join(folder, "limits.csv")
    limits.to_csv(lpath, index=False)
    return path, lpath, df


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    apply_theme(app, dark=False)
    return app


@pytest.fixture()
def win(qapp, tmp_path):
    path, lpath, df = write_station(str(tmp_path))
    w = MainWindow(apply_theme(qapp, dark=False))
    w.show()
    w.open_path(path)
    qapp.processEvents()
    yield w, path, lpath, df
    for r in w.report_windows + w.plot_windows:
        r.close()
    w.close()


def test_open_shows_data_and_steps(win):
    w, _path, _l, df = win
    assert w.data_model.rowCount() == len(df) and w.data_model.columnCount() == len(df.columns)
    assert w.data_model.headerData(0, 2) == "1"  # row numbers from 1 (Qt.Orientation.Vertical == 2)
    assert w.steps.is_done("Data") and w.steps.detail_text("Data") == f"{len(df)} rows · {len(df.columns)} columns"
    assert w.steps.detail_text("Variables") == "4 selected"
    assert not w.steps.is_done("Clean")


def test_open_excel_sheet_and_first_row(qapp, tmp_path):
    _p, _l, df = write_station(str(tmp_path))
    xlsx = str(tmp_path / "book.xlsx")
    limit_row = pd.DataFrame([{c: ("UpperLimit--->" if c == SN else None) for c in df.columns}])
    with pd.ExcelWriter(xlsx) as xw:
        pd.DataFrame({"a": [1]}).to_excel(xw, sheet_name="notes", index=False)
        pd.concat([limit_row, df]).to_excel(xw, sheet_name="measurements", index=False)
    m = WorkspaceModel()
    assert m.sheets(xlsx) == ["notes", "measurements"]
    m.load(xlsx, "measurements", first_data_row=3)  # skip the limit row under the header
    assert len(m.data) == len(df) and m.data[SN].iloc[0] == "SN0000"
    assert set(VARS) <= set(m.variables)


def test_variables_dialog_and_panel_sync(win, qapp):
    w, *_ = win
    dlg = VariablesDialog(w, w.model.numeric_columns(), w.model.variables)
    dlg.search.setText("uni")
    dlg._set_all(False)  # only the visible match is unchecked
    assert set(dlg.selected()) == set(VARS) - {"Uniformity_pct"}
    w.choose_variables(dlg.selected())
    assert w.steps.detail_text("Variables") == "3 selected"
    w.select_column("Uniformity_pct")
    assert not w.panel.include.isChecked()
    w.panel.include.setChecked(True)
    assert "Uniformity_pct" in w.model.variables and w.steps.detail_text("Variables") == "4 selected"


def test_duplicates_listed_with_reason(win):
    w, *_ = win
    n = w.remove_duplicates()
    assert n == 8
    assert w.steps.is_done("Clean") and "-8 duplicates" in w.steps.detail_text("Clean")
    assert len(w.model.excluded) == 8 and set(w.model.excluded["Reason"]) == {"duplicate (AAB rule)"}
    assert w.excluded_model.rowCount() == 8 and w.tabs.tabText(2) == "Excluded rows (8)"
    assert len(w.model.data) == 120 and w.model.data.index.min() == 1


def test_outlier_preview_matches_exclusion(win):
    w, *_ = win
    w.remove_duplicates()
    dlg = OutlierDialog(w, w.model, w.colors)
    preview = w.model.preview_outliers(dlg.tail.value(), dlg.q.value())
    assert 6 in set(preview["Row"])  # the planted 9000 is file data row 6
    n = preview["Row"].nunique()
    assert dlg.count.text() == f"{n} row{'s' if n != 1 else ''} would be excluded" and dlg.exclude_button.isEnabled()
    before = set(w.model.data.index)
    removed = w.apply_outliers(dlg.tail.value(), dlg.q.value())
    gone = before - set(w.model.data.index)
    assert gone == set(preview["Row"]) and removed == len(gone)
    assert any("outlier in Contrast_Ratio" in r for r in w.model.excluded["Reason"])


def test_spec_file_and_panel_editing(win):
    w, _p, lpath, _df = win
    w.load_limits_path(lpath)
    assert w.steps.detail_text("Spec limits") == "4 / 4 set"
    w.select_column("Response_ms")
    w.panel.lsl.setText("5")
    w.panel.usl.setText("4")
    assert not w.panel.apply_spec() and "smaller" in w.panel.error.text()
    w.panel.lsl.setText("2")
    w.panel.usl.setText("15")
    w.panel.target.setText("")
    assert w.panel.apply_spec()
    assert w.model.spec("Response_ms") == (2.0, 15.0, None)
    w.panel.lsl.setText("abc")
    assert not w.panel.apply_spec() and "numbers" in w.panel.error.text()


def test_panel_distribution_reaches_report(win, qapp):
    w, _p, lpath, _df = win
    w.load_limits_path(lpath)
    w.select_column("Response_ms")
    idx = next(i for i, (_label, key) in enumerate(DIST_CHOICES) if key == "weibull")
    w.panel.dist.setCurrentIndex(idx)
    rep = w.run_capability(background=False)
    assert rep is not None
    assert rep.report.variables["Response_ms"].fit.key == "weibull"
    row = next(r for r in w.spec_tab.model.rows if r["Variable"] == "Response_ms")
    assert row["Distribution"] == "weibull"


def test_report_numbers_follow_processed_data(win):
    w, _p, lpath, _df = win
    w.remove_duplicates()
    w.load_limits_path(lpath)
    rep = w.run_capability(background=False)
    for name in VARS:
        x = w.model.data[name].to_numpy(float)
        lsl, usl, target = w.model.spec(name)
        cap, best, _ = ce.analyze(x, lsl, usl, target)
        r = rep.report.variables[name]
        assert r.fit.key == best.key and r.capability.ppk == cap.ppk and r.capability.n == len(x)


def test_export_processed_data(win, tmp_path):
    w, *_ = win
    w.remove_duplicates()
    csv = w.export_data_path(str(tmp_path / "out.csv"))
    back = pd.read_csv(csv, index_col=0)
    assert back.shape == w.model.data.shape
    assert np.allclose(back["Contrast_Ratio"], w.model.data["Contrast_Ratio"])
    xlsx = w.export_data_path(str(tmp_path / "out.xlsx"))
    assert pd.read_excel(xlsx, index_col=0).shape == w.model.data.shape


def test_nothing_loaded_state(qapp):
    w = MainWindow(apply_theme(qapp, dark=True))
    assert not w.act_pc.isEnabled() and not w.act_clean.isEnabled()
    assert w.empty.isVisibleTo(w)
    assert not w.act_box.isEnabled() and not w.act_corr.isEnabled()
    assert "Open a file" in w.act_box.toolTip()
    assert w.open_box_plot() is None and w.open_correlation() is None
    w.close()
    apply_theme(qapp, dark=False)


def test_duplicates_need_station_columns(qapp, tmp_path):
    pd.DataFrame({"A": np.arange(10.0)}).to_csv(tmp_path / "plain.csv", index=False)
    w = MainWindow(apply_theme(qapp, dark=False))
    w.open_path(str(tmp_path / "plain.csv"))
    assert not w.act_dupes.isEnabled()
    with pytest.raises(ValueError, match=SN):
        w.model.remove_duplicates()
    w.close()
