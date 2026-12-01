"""Box plot and correlation windows, and the one-shot report export (offscreen Qt)."""

import copy
import os
import re

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import pytest  # noqa: E402

pytest.importorskip("PySide6")

from matplotlib.patches import PathPatch, Rectangle  # noqa: E402
from openpyxl import load_workbook  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from scipy import stats  # noqa: E402

from src.qt import report_render as rr  # noqa: E402
from src.qt.main_window import MainWindow  # noqa: E402
from src.qt.plot_windows import BoxPlotWindow, CorrelationWindow, chromaticity_pair  # noqa: E402
from src.qt.report_model import ReportModel, spec_for  # noqa: E402
from src.qt.report_window import CapabilityReportWindow, ExportDialog  # noqa: E402
from src.qt.theme import apply_theme, fmt, fmt_g  # noqa: E402
from unit_tests.test_qt_main import VARS, write_station  # noqa: E402

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def make_data(seed=11, n=200):
    rng = np.random.default_rng(seed)
    data = pd.DataFrame({
        "Center_Luminance": rng.lognormal(np.log(520), 0.05, n),
        "Contrast_Ratio": rng.normal(1500, 60, n),
        "White_x": rng.normal(0.313, 0.0015, n),
        "Response_ms": 4 + rng.weibull(1.6, n) * 2.5,
    })
    data["White_y"] = 0.329 + 0.6 * (data["White_x"] - 0.313) + rng.normal(0, 0.0008, n)
    limits = pd.DataFrame({"Variable": ["Center_Luminance", "Contrast_Ratio", "White_x", "White_y", "Response_ms"],
                           "LSL": [440, 1250, 0.308, 0.325, None], "USL": [610, 1750, 0.318, 0.333, 16],
                           "Target": [520, 1500, 0.313, 0.329, None]})
    return data, limits


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture(scope="module")
def dataset():
    return make_data()


@pytest.fixture(scope="module")
def base_report(dataset):
    data, limits = dataset
    return ReportModel(data, limits, ["Center_Luminance", "Contrast_Ratio", "White_x", "Response_ms"])


@pytest.fixture()
def report_win(qapp, base_report):
    w = CapabilityReportWindow(copy.deepcopy(base_report), apply_theme(qapp, dark=False), "demo.csv")
    w.show()
    qapp.processEvents()
    yield w
    w.close()


def spec_fn(limits):
    return lambda n: spec_for(limits, n)


def pdf_pages(path):
    return len(re.findall(rb"/Type\s*/Page[^s]", open(path, "rb").read()))


def table_texts(fig, axis_index):
    """Cell texts of the matplotlib table on one axes, keyed by (row, col)."""
    tab = fig.axes[axis_index].tables[0]
    return {k: c.get_text().get_text() for k, c in tab.get_celld().items()}


# ---------------------------------------------------------------------------
# Report export
# ---------------------------------------------------------------------------

def test_export_all_formats(report_win, tmp_path):
    out = report_win.export_report(str(tmp_path), "rep", ("pdf", "png", "excel"))
    names = report_win.report.names()
    pdf = tmp_path / "rep.pdf"
    assert pdf.exists() and pdf_pages(pdf) == 2 + len(names)
    pngs = sorted(p for p in out if p.endswith(".png"))
    assert len(pngs) == 2 + len(names)
    for p in pngs:
        assert open(p, "rb").read(8) == PNG_MAGIC and os.path.getsize(p) > 10_000
    wb = load_workbook(tmp_path / "rep.xlsx")
    assert {"Process_Capability", "AICc_Comparison", "Charts"} <= set(wb.sheetnames)
    assert len(wb["Charts"]._images) == 1 + len(names)  # index plot + one per variable


def test_export_numbers_match_screen(report_win, tmp_path):
    rep = report_win.report
    report_win.select_distribution("Contrast_Ratio", "normal")
    report_win.export_report(str(tmp_path), "rep", ("excel",))
    df = pd.read_excel(tmp_path / "rep.xlsx", sheet_name="Process_Capability")
    for name in rep.names():
        row = df[df.iloc[:, 0] == name].iloc[0]
        ppk_col = [c for c in df.columns if str(c).lower() == "ppk"][0]
        assert row[ppk_col] == pytest.approx(rep.variables[name].capability.ppk, rel=1e-9)
        # detail page: the same rows and the same text as the indices table on screen
        cells = table_texts(rr.detail_figure(rep, name), 1)
        on_screen = [(k, fmt(v)) for k, v in rr.index_rows(rep.variables[name])]
        in_figure = [(cells[(i + 1, 0)], cells[(i + 1, 1)]) for i in range(len(on_screen))]
        assert in_figure == on_screen
    # the chosen distribution is what gets exported, and normal shows the within indices
    assert any(k == "Cpk (within)" for k, _v in rr.index_rows(rep.variables["Contrast_Ratio"]))
    summary = table_texts(rr.summary_figure(rep), 0)
    process_rows = {summary[(r, 0)]: r for r in range(1, len(rep.names()) + 1)}
    for name in rep.names():
        r = process_rows[name]
        assert summary[(r, 1)] == rep.variables[name].distribution_label
        assert summary[(r, 8)] == fmt(rep.variables[name].capability.ppk)


def test_export_only_expanded(report_win, tmp_path):
    report_win._set_all_details(False)
    keep = report_win.report.names()[1]
    report_win.detail_sections[keep].set_expanded(True)
    assert report_win.export_names(True) == [keep]
    out = report_win.export_report(str(tmp_path), "part", ("pdf", "png"), only_expanded=True)
    assert pdf_pages(tmp_path / "part.pdf") == 3
    assert sorted(os.path.basename(p) for p in out if p.endswith(".png")) == \
        sorted(["summary.png", "capability_index_plot.png", f"{keep}.png"])


def test_export_dialog_values(report_win, tmp_path):
    dlg = ExportDialog(report_win, str(tmp_path), "base", 1, 4)
    assert dlg.values() == (str(tmp_path), "base", ["pdf", "excel"], False)
    dlg.png.setChecked(True)
    dlg.excel.setChecked(False)
    dlg.expanded.setChecked(True)
    dlg.base.setText("  ")
    assert dlg.values() == (str(tmp_path), "report", ["pdf", "png"], True)
    assert report_win.act_export.text() == "Export report…"


# ---------------------------------------------------------------------------
# Box plot
# ---------------------------------------------------------------------------

def test_box_stats_match_numpy(dataset):
    data, limits = dataset
    x = data["Center_Luminance"].to_numpy()
    s = rr.box_stats(x, 500, 560)
    assert s["N"] == len(x)
    assert s["Mean"] == pytest.approx(x.mean()) and s["Median"] == pytest.approx(np.median(x))
    assert s["Std Dev"] == pytest.approx(x.std(ddof=1))
    assert s["Out of spec %"] == pytest.approx(((x < 500) | (x > 560)).mean() * 100)


def test_box_window_modes(qapp, dataset, tmp_path):
    data, limits = dataset
    names = list(limits["Variable"])
    w = BoxPlotWindow(data, names, spec_fn(limits), apply_theme(qapp, dark=False), "demo.csv")
    assert w.mode() == "normalized"  # several variables have both limits
    assert any("Response_ms" in n for n in w.notes)  # USL only: left out of the normalized plot
    assert w.table.rowCount() == len(names)
    w.set_mode("multiple")
    assert len(w.pane.figure.axes) == len(names)
    w.set_mode("single")
    w.list.setCurrentRow(2)
    assert w.plotted() == [names[2]] and w.table.rowCount() == 1
    assert w.table.item(0, 2).text() == fmt_g(data[names[2]].mean())
    w.orient_box.setCurrentIndex(1)
    w.violin_box.setChecked(False)
    w.set_mode("normalized")
    w.set_checked(["White_x", "White_y"])
    assert w.checked() == ["White_x", "White_y"] and w.table.rowCount() == 2
    w.set_checked([])
    assert w.table.rowCount() == 0
    w.search.setText("white")
    assert [w.list.item(i).isHidden() for i in range(w.list.count())] == ["white" not in n.lower() for n in names]
    out = w.save_plot(str(tmp_path / "box.png"))
    assert open(out, "rb").read(8) == PNG_MAGIC
    w.set_checked(names)
    w.copy_stats()
    lines = QGuiApplication.clipboard().text().splitlines()
    assert lines[0].split("\t")[0] == "Variable" and len(lines) == 1 + len(names)
    w.close()


def test_box_has_no_notch(dataset):
    # a single box has no second median to compare a notch against, so boxes are drawn plain
    data, limits = dataset
    for mode in ("single", "multiple"):
        fig, _ = rr.box_figure(data, ["Center_Luminance", "Contrast_Ratio"], spec_fn(limits), mode=mode)
        boxes = [p for ax in fig.axes for p in ax.patches if isinstance(p, PathPatch)]
        # a plain box path is 4 corners + back to start + close = 6 vertices; a notched one has 12
        assert boxes and all(len(p.get_path().vertices) == 6 for p in boxes)


def test_normalized_box_scaling(dataset):
    data, limits = dataset
    fig, notes = rr.box_figure(data, ["Contrast_Ratio"], spec_fn(limits), mode="normalized")
    # (x - target) / (USL - LSL): the median line sits where the scaled median is
    median_line = [ln for ln in fig.axes[0].lines if ln.get_color() == rr.C["accent"]][0]
    expected = (np.median(data["Contrast_Ratio"]) - 1500) / 500
    assert median_line.get_ydata()[0] == pytest.approx(expected)
    assert notes == []


# ---------------------------------------------------------------------------
# Correlation
# ---------------------------------------------------------------------------

def test_chromaticity_pair():
    assert chromaticity_pair(["A", "White_x", "Red_y", "White_y"]) == ("White_x", "White_y")
    assert chromaticity_pair(["CIE x", "CIE y"]) == ("CIE x", "CIE y")
    assert chromaticity_pair(["Index", "Max", "Flux"]) is None


def test_correlation_stats_match_scipy(dataset):
    data, _ = dataset
    s = rr.correlation_stats(data, "White_x", "White_y")
    ref = stats.linregress(data["White_x"], data["White_y"])
    assert s["n"] == len(data)
    assert s["slope"] == pytest.approx(ref.slope) and s["intercept"] == pytest.approx(ref.intercept)
    assert s["r_squared"] == pytest.approx(ref.rvalue ** 2) and s["p_value"] == pytest.approx(ref.pvalue)
    assert s["correlation"] == pytest.approx(np.corrcoef(data["White_x"], data["White_y"])[0, 1])


def test_correlation_window(qapp, dataset, tmp_path):
    data, limits = dataset
    names = list(limits["Variable"])
    w = CorrelationWindow(data, names, spec_fn(limits), apply_theme(qapp, dark=False), "demo.csv")
    assert w.xy() == ("White_x", "White_y")  # the x / y pair is picked first
    rows = dict(w.stats_rows())
    assert rows["R²"] == fmt_g(stats.linregress(data["White_x"], data["White_y"]).rvalue ** 2)
    main_ax = [a for a in w.pane.figure.axes if a.get_xlabel() == "White_x"][0]
    assert any(isinstance(p, Rectangle) and p.get_linestyle() == "--" for p in main_ax.patches)  # spec box
    w.swap()
    assert w.xy() == ("White_y", "White_x")
    w.hist_check.setChecked(False)
    assert len(w.pane.figure.axes) == 1
    w.set_xy("Response_ms", "Response_ms")
    assert "same column" in w.note_label.text()
    assert [a.text() for a in w.pane.toolbar.actions() if a.text()][:5] == ["Home", "Back", "Forward", "Pan", "Zoom"]
    assert "save_figure" not in w.pane.toolbar._actions  # saving goes through the window's own button
    out = w.save_plot(str(tmp_path / "corr.pdf"))
    assert open(out, "rb").read(4) == b"%PDF"
    w.close()


# ---------------------------------------------------------------------------
# Main window buttons
# ---------------------------------------------------------------------------

def test_main_window_opens_plots_with_current_specs(qapp, tmp_path):
    path, lpath, _df = write_station(str(tmp_path))
    w = MainWindow(apply_theme(qapp, dark=False))
    w.open_path(path)
    w.load_limits_path(lpath)
    assert w.act_box.isEnabled() and w.act_corr.isEnabled()
    w.model.set_spec("Response_ms", 1.0, 16.0, None)
    box = w.open_box_plot()
    assert box.variables == w.model.variables
    assert box.specs["Response_ms"] == (1.0, 16.0, None)
    assert box.specs["Contrast_Ratio"] == w.model.spec("Contrast_Ratio")
    assert len(box.data) == len(w.model.data)
    corr = w.open_correlation()
    assert corr.xy() == (VARS[0], VARS[1])
    w.model.set_variables([VARS[0]])
    w.refresh()
    assert w.act_box.isEnabled() and not w.act_corr.isEnabled()
    for win in w.plot_windows:
        win.close()
    w.close()


def test_chinese_column_names_render(tmp_path):
    import warnings
    if not rr.FALLBACK_FONTS:
        pytest.skip("no CJK font installed on this machine")
    rng = np.random.default_rng(5)
    data = pd.DataFrame({"中心亮度": rng.normal(520, 20, 80), "均勻度": rng.normal(95, 2, 80)})
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        fig, _ = rr.box_figure(data, ["中心亮度"], lambda n: (440, 610, 520), mode="single")
        fig.savefig(tmp_path / "zh.png")  # the title is bold, the tick label regular: both weights
        rr.correlation_figure(data, "中心亮度", "均勻度", lambda n: (None, None, None)).savefig(tmp_path / "zh2.pdf")
    assert not [w for w in caught if "missing from" in str(w.message)]  # "Glyph … missing from current font"
