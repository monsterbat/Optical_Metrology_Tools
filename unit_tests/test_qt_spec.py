"""Spec limits table: editing, validation, pasting from Excel, save/import, clearing."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pandas as pd  # noqa: E402
import pytest  # noqa: E402

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from src.qt.main_window import MainWindow, SpecTableModel  # noqa: E402
from src.qt.theme import apply_theme  # noqa: E402
from unit_tests.test_qt_main import VARS, write_station  # noqa: E402

COLS = SpecTableModel.COLUMNS


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture()
def win(qapp, tmp_path):
    path, lpath, _df = write_station(str(tmp_path))
    w = MainWindow(apply_theme(qapp, dark=False))
    w.show()
    w.open_path(path)
    yield w, lpath, tmp_path
    for r in w.report_windows:
        r.close()
    w.close()


def cell(w, name, col):
    m = w.spec_tab.model
    return m.index(m.names().index(name), COLS.index(col))


def test_table_lists_variables_and_edits_flow_through(win):
    w, lpath, _ = win
    m = w.spec_tab.model
    assert m.names() == VARS
    assert m.data(cell(w, "Contrast_Ratio", "Check")) == "no limits"
    w.select_column("Contrast_Ratio")
    assert m.setData(cell(w, "Contrast_Ratio", "LSL"), "1250")
    assert m.setData(cell(w, "Contrast_Ratio", "USL"), "1750")
    assert w.model.spec("Contrast_Ratio") == (1250.0, 1750.0, None)
    assert m.data(cell(w, "Contrast_Ratio", "Check")) == "ok"
    assert w.panel.lsl.text() == "1250" and w.panel.usl.text() == "1750"  # column panel follows
    assert w.steps.detail_text("Spec limits") == "1 / 4 set"
    assert w.tabs.tabText(1) == "Spec limits (1/4)"


def test_invalid_edits_are_rejected_with_a_reason(win):
    w, *_ = win
    m = w.spec_tab.model
    m.setData(cell(w, "Contrast_Ratio", "LSL"), "1250")
    m.setData(cell(w, "Contrast_Ratio", "USL"), "1750")
    assert not m.setData(cell(w, "Contrast_Ratio", "LSL"), "abc") and "numbers" in m.last_error
    assert not m.setData(cell(w, "Contrast_Ratio", "LSL"), "1800") and "smaller" in m.last_error
    assert not m.setData(cell(w, "Contrast_Ratio", "Target"), "2000") and "Target" in m.last_error
    assert w.model.spec("Contrast_Ratio") == (1250.0, 1750.0, None)  # unchanged
    assert "Target" in w.spec_tab.message.text()


def test_paste_with_header_in_any_column_order(win):
    w, *_ = win
    text = "USL\tVariable\tLSL\tTarget\n610\tCenter_Luminance\t440\t520\n\tUniformity_pct\t88\t\n16\tResponse_ms\t\t\n"
    msg = w.paste_text(text)
    assert "3 variables" in msg
    assert w.model.spec("Center_Luminance") == (440.0, 610.0, 520.0)
    assert w.model.spec("Uniformity_pct") == (88.0, None, None)
    assert w.model.spec("Response_ms") == (None, 16.0, None)


def test_paste_without_header_reports_unknown_names_and_errors(win):
    w, *_ = win
    text = "Contrast_Ratio\t1250\t1500\t1750\nNot_A_Column\t1\t2\t3\nCenter_Luminance\t600\t\t500\n"
    msg = w.paste_text(text)
    assert w.model.spec("Contrast_Ratio") == (1250.0, 1750.0, 1500.0)
    assert "Not_A_Column" in msg and "Center_Luminance" in msg and "rejected" in msg
    assert w.model.spec("Center_Luminance") == (None, None, None)


def test_paste_single_column_fills_down_from_selected_cell(win):
    w, *_ = win
    w.spec_tab.view.setCurrentIndex(cell(w, "Uniformity_pct", "LSL"))
    msg = w.paste_text("85\n1200\n2\n")
    assert "3 values" in msg
    assert w.model.spec("Uniformity_pct")[0] == 85.0
    assert w.model.spec("Contrast_Ratio")[0] == 1200.0
    assert w.model.spec("Response_ms")[0] == 2.0


def test_clipboard_paste_button(win):
    w, *_ = win
    QGuiApplication.clipboard().setText("Variable\tLSL\tTarget\tUSL\nResponse_ms\t\t\t15\n")
    w.paste_specs()
    assert w.model.spec("Response_ms") == (None, 15.0, None)


def test_save_and_import_round_trip(win, qapp, tmp_path):
    w, lpath, _ = win
    w.load_limits_path(lpath)
    m = w.spec_tab.model
    assert m.setData(cell(w, "Response_ms", "Distribution"), "weibull")
    for ext in ("csv", "xlsx"):
        out = w.save_limits_path(str(tmp_path / f"saved.{ext}"))
        fresh = MainWindow(apply_theme(qapp, dark=False))
        fresh.open_path(w.model.core.file_path)
        fresh.load_limits_path(out)
        for name in VARS:
            assert fresh.model.spec(name) == w.model.spec(name), (ext, name)
        assert fresh.model.distributions == {"Response_ms": "weibull"}
        fresh.close()
    saved = pd.read_csv(tmp_path / "saved.csv")
    assert list(saved.columns) == ["Variable", "LSL", "USL", "Target", "Show Limits", "Distribution"]


def test_old_format_limits_still_load(win):
    w, lpath, _ = win
    assert list(pd.read_csv(lpath).columns) == ["Variable", "LSL", "USL", "Target"]
    w.load_limits_path(lpath)
    assert w.model.spec("Center_Luminance") == (440.0, 610.0, 520.0)
    assert w.model.distributions == {}


def test_table_distribution_reaches_report(win):
    w, lpath, _ = win
    w.load_limits_path(lpath)
    w.spec_tab.model.setData(cell(w, "Center_Luminance", "Distribution"), "gamma")
    rep = w.run_capability(background=False)
    assert rep.report.variables["Center_Luminance"].fit.key == "gamma"
    assert w.spec_tab.model.data(cell(w, "Center_Luminance", "Distribution")) == "Gamma"


def test_delete_and_clear_all(win, monkeypatch):
    w, lpath, _ = win
    w.load_limits_path(lpath)
    view = w.spec_tab.view
    view.setCurrentIndex(cell(w, "Center_Luminance", "LSL"))
    view.selectionModel().select(cell(w, "Center_Luminance", "USL"), view.selectionModel().SelectionFlag.Select)
    assert w.clear_selected_specs() == 2
    assert w.model.spec("Center_Luminance") == (None, None, 520.0)
    from PySide6.QtWidgets import QMessageBox
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    w.clear_all_specs()
    assert all(w.model.spec(v) == (None, None, None) for v in VARS)
    assert w.steps.detail_text("Spec limits") == "0 / 4 set"


def test_show_all_numeric_columns(win):
    w, *_ = win
    w.choose_variables(["Contrast_Ratio"])
    assert w.spec_tab.model.names() == ["Contrast_Ratio"]
    w.spec_tab.all_box.setChecked(True)
    assert w.spec_tab.model.names() == VARS
