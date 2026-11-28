"""Process capability report window (PySide6), laid out like a JMP report.

Left: an outline of the report. Right: collapsible sections -
an overall summary table, a Ppk index plot, and one detail section per
variable (histogram with the fitted curve and spec lines, indices,
nonconformance, and a distribution comparison the user can click to switch
distributions). Every number comes from ReportModel / capability_engine.
"""

from __future__ import annotations

import math
import os
from datetime import datetime
from typing import Callable, Dict, List, Optional, Sequence

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt
from PySide6.QtGui import QAction, QColor, QFont, QGuiApplication, QPalette
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QComboBox, QFileDialog, QFrame, QHBoxLayout, QHeaderView,
    QLabel, QMainWindow, QMenu, QScrollArea, QSizePolicy, QSplitter, QTableView, QTableWidget,
    QTableWidgetItem, QToolBar, QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from src.core import capability_engine as ce
from src.qt import icons
from src.qt.report_model import PPK_GOALS, ReportModel

# ---------------------------------------------------------------------------
# Theme
# ---------------------------------------------------------------------------

LIGHT = dict(window="#f6f7f9", base="#ffffff", alt="#f3f4f6", text="#1d1f24", dim="#5c5f68", line="#d7d9de",
             header="#eef0f3", accent="#1c4f96", warn="#8a5300", bar="#9db7dc", bar_low="#c98a1a",
             spec="#b26a00", target="#5c5f68", select="#dbe7fb")
DARK = dict(window="#1f2024", base="#26282d", alt="#2c2e34", text="#e8e9ed", dim="#a3a5ad", line="#3a3d44",
            header="#2f3238", accent="#8ab8ff", warn="#ffcf6b", bar="#4f6f9f", bar_low="#c98a1a",
            spec="#ffb347", target="#a3a5ad", select="#2f4566")


def system_prefers_dark() -> bool:
    hints = QGuiApplication.styleHints()
    try:
        return hints.colorScheme() == Qt.ColorScheme.Dark
    except AttributeError:  # Qt older than 6.5
        return False


def apply_theme(app: QApplication, dark: Optional[bool] = None) -> Dict[str, str]:
    """Fusion style with a light or dark palette (default: follow the system)."""
    colors = DARK if (system_prefers_dark() if dark is None else dark) else LIGHT
    app.setStyle("Fusion")
    pal = QPalette()
    pal.setColor(QPalette.ColorRole.Window, QColor(colors["window"]))
    pal.setColor(QPalette.ColorRole.Base, QColor(colors["base"]))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor(colors["alt"]))
    pal.setColor(QPalette.ColorRole.Text, QColor(colors["text"]))
    pal.setColor(QPalette.ColorRole.WindowText, QColor(colors["text"]))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor(colors["text"]))
    pal.setColor(QPalette.ColorRole.Button, QColor(colors["header"]))
    pal.setColor(QPalette.ColorRole.Highlight, QColor(colors["select"]))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor(colors["text"]))
    pal.setColor(QPalette.ColorRole.ToolTipBase, QColor(colors["base"]))
    pal.setColor(QPalette.ColorRole.ToolTipText, QColor(colors["text"]))
    pal.setColor(QPalette.ColorRole.PlaceholderText, QColor(colors["dim"]))
    app.setPalette(pal)
    app.setStyleSheet(
        f"QToolBar{{border-bottom:1px solid {colors['line']};spacing:6px;padding:4px;}}"
        f"QTableView,QTableWidget,QTreeWidget{{border:1px solid {colors['line']};gridline-color:{colors['line']};}}"
        f"QHeaderView::section{{background:{colors['header']};color:{colors['text']};border:none;"
        f"border-right:1px solid {colors['line']};border-bottom:1px solid {colors['line']};padding:3px 6px;font-weight:600;}}"
        f"QFrame#section{{border:1px solid {colors['line']};border-radius:8px;background:{colors['base']};}}"
        f"QWidget#sectionHeader{{background:{colors['header']};border-top-left-radius:8px;border-top-right-radius:8px;}}"
        f"QLabel#dim{{color:{colors['dim']};}}"
        "QToolButton::menu-indicator{image:none;width:0px;}"
    )
    pg.setConfigOptions(antialias=True)
    return colors


def fmt(value, digits: int = 3) -> str:
    if value is None:
        return "-"
    try:
        v = float(value)
    except (TypeError, ValueError):
        return str(value)
    if not math.isfinite(v):
        return "-"
    return f"{v:.{digits}f}"


def fmt_g(value) -> str:
    if value is None:
        return "-"
    try:
        v = float(value)
    except (TypeError, ValueError):
        return str(value)
    return "-" if not math.isfinite(v) else f"{v:.6g}"


# ---------------------------------------------------------------------------
# Summary table
# ---------------------------------------------------------------------------

class SummaryModel(QAbstractTableModel):
    INDEX_COLS = {"Ppk", "Cpk"}

    def __init__(self, report: ReportModel, colors: Dict[str, str]):
        super().__init__()
        self.report = report
        self.colors = colors
        self.rows = report.summary_rows()

    def refresh(self):
        self.beginResetModel()
        self.rows = self.report.summary_rows()
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(ReportModel.SUMMARY_COLUMNS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return ReportModel.SUMMARY_COLUMNS[section]
        return None

    def _text(self, col: str, value):
        if col in ("Process", "Distribution"):
            return str(value)
        if col == "N":
            return str(value)
        if col in self.INDEX_COLS:
            return fmt(value, 3)
        if col.endswith("% Outside"):
            return fmt(value, 4)
        return fmt_g(value)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row, col = self.rows[index.row()], ReportModel.SUMMARY_COLUMNS[index.column()]
        value = row[index.column()]
        if role == Qt.ItemDataRole.DisplayRole:
            return self._text(col, value)
        if role == Qt.ItemDataRole.UserRole:  # sort key
            if isinstance(value, (int, float)) and value is not None and math.isfinite(float(value)):
                return float(value)
            return str(value) if value is not None else ""
        if role == Qt.ItemDataRole.TextAlignmentRole:
            if col in ("Process", "Distribution"):
                return int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        low = col == "Ppk" and value is not None and value < self.report.goal
        if role == Qt.ItemDataRole.ForegroundRole and low:
            return QColor(self.colors["warn"])
        if role == Qt.ItemDataRole.FontRole and low:
            f = QFont()
            f.setBold(True)
            return f
        if role == Qt.ItemDataRole.ToolTipRole and low:
            return f"Ppk below the goal of {self.report.goal:.2f}"
        return None


# ---------------------------------------------------------------------------
# Building blocks
# ---------------------------------------------------------------------------

class Section(QFrame):
    """Collapsible report section with an options menu, like a JMP outline box."""

    def __init__(self, title: str, colors: Dict[str, str], menu_actions: Sequence[tuple] = ()):
        super().__init__()
        self.setObjectName("section")
        self.colors = colors
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        header = QWidget()
        header.setObjectName("sectionHeader")
        hl = QHBoxLayout(header)
        hl.setContentsMargins(6, 3, 6, 3)
        self.toggle = QToolButton()
        self.toggle.setCheckable(True)
        self.toggle.setChecked(True)
        self.toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.toggle.setAutoRaise(True)
        self.toggle.setStyleSheet("QToolButton{font-weight:600;border:none;}")
        self.toggle.clicked.connect(self.set_expanded)
        hl.addWidget(self.toggle)
        hl.addStretch(1)
        self.menu_button = QToolButton()
        self.menu_button.setAutoRaise(True)
        self.menu_button.setIcon(icons.icon("ellipsis", QColor(colors["text"])))
        self.menu_button.setToolTip("Options")
        self.menu_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(self.menu_button)
        for label, callback in menu_actions:
            menu.addAction(label, callback)
        self.menu_button.setMenu(menu)
        self.menu_button.setVisible(bool(menu_actions))
        hl.addWidget(self.menu_button)
        outer.addWidget(header)
        self.body = QWidget()
        self.body_layout = QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(8, 8, 8, 8)
        outer.addWidget(self.body)
        self.set_title(title)
        self.set_expanded(True)

    def set_title(self, title: str):
        self.toggle.setText(title)

    def set_expanded(self, expanded: bool):
        self.toggle.setChecked(expanded)
        self.toggle.setIcon(icons.icon("chevron-down" if expanded else "chevron-right", QColor(self.colors["text"])))
        self.body.setVisible(expanded)

    def is_expanded(self) -> bool:
        return self.body.isVisible() or self.toggle.isChecked()

    def clear(self):
        while self.body_layout.count():
            item = self.body_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
            elif item.layout():
                _clear_layout(item.layout())


def _clear_layout(layout):
    while layout.count():
        item = layout.takeAt(0)
        if item.widget():
            item.widget().deleteLater()
        elif item.layout():
            _clear_layout(item.layout())


def small_table(headers: Sequence[str], rows: Sequence[Sequence[str]], align_right_from: int = 1) -> QTableWidget:
    t = QTableWidget(len(rows), len(headers))
    t.setHorizontalHeaderLabels(list(headers))
    t.verticalHeader().setVisible(False)
    t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    t.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
    t.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    for r, row in enumerate(rows):
        for c, text in enumerate(row):
            item = QTableWidgetItem(text)
            if c >= align_right_from:
                item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            t.setItem(r, c, item)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    t.resizeRowsToContents()
    height = t.horizontalHeader().height() + sum(t.rowHeight(r) for r in range(len(rows))) + 4
    t.setFixedHeight(height)
    t.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    return t


def style_plot(plot: pg.PlotWidget, colors: Dict[str, str]):
    plot.setBackground(colors["base"])
    for name in ("left", "bottom"):
        axis = plot.getAxis(name)
        axis.setPen(pg.mkPen(colors["dim"]))
        axis.setTextPen(pg.mkPen(colors["text"]))
    plot.setMenuEnabled(False)


# ---------------------------------------------------------------------------
# Window
# ---------------------------------------------------------------------------

class CapabilityReportWindow(QMainWindow):
    def __init__(self, report: ReportModel, colors: Dict[str, str], source_name: str = "",
                 source_path: Optional[str] = None):
        super().__init__()
        self.report = report
        self.colors = colors
        self.source_name = source_name
        self.source_path = source_path
        self.setWindowTitle(f"Process Capability — {len(report.names())} processes"
                            + (f" — {source_name}" if source_name else ""))
        self.resize(1400, 900)
        self.detail_sections: Dict[str, Section] = {}
        self.compare_tables: Dict[str, QTableWidget] = {}
        self._build_toolbar()
        self._build_body()
        skipped = ", ".join(f"{k} ({v})" for k, v in report.skipped.items())
        self.statusBar().showMessage(
            f"{len(report.names())} processes · Best Fit = lowest AICc among the JMP {report.jmp_version} candidates"
            + (f" · skipped: {skipped}" if skipped else ""))

    # -- toolbar ------------------------------------------------------------
    def _build_toolbar(self):
        tb = QToolBar("Report")
        tb.setMovable(False)
        tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.addToolBar(tb)
        c = QColor(self.colors["text"])
        tb.addAction(icons.icon("copy", c), "Copy summary", self.copy_summary)
        tb.addAction(icons.icon("file-down", c), "Export Excel…", self._export_excel_dialog)
        tb.addSeparator()
        tb.addAction(icons.icon("chevron-down", c), "Expand all", lambda: self._set_all_details(True))
        tb.addAction(icons.icon("chevron-right", c), "Collapse details", lambda: self._set_all_details(False))
        tb.addSeparator()
        goal_label = QLabel(" Ppk goal ")
        tb.addWidget(goal_label)
        self.goal_box = QComboBox()
        for g in PPK_GOALS:
            self.goal_box.addItem(f"{g:.2f}", g)
        self.goal_box.setCurrentIndex(PPK_GOALS.index(self.report.goal) if self.report.goal in PPK_GOALS else 1)
        self.goal_box.currentIndexChanged.connect(lambda _i: self.set_goal(self.goal_box.currentData()))
        tb.addWidget(self.goal_box)

    # -- body ---------------------------------------------------------------
    def _build_body(self):
        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.outline = QTreeWidget()
        self.outline.setHeaderHidden(True)
        self.outline.setMinimumWidth(180)
        self.outline.itemClicked.connect(self._on_outline_clicked)
        splitter.addWidget(self.outline)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget()
        self.content_layout = QVBoxLayout(content)
        self.content_layout.setContentsMargins(10, 10, 10, 10)
        self.content_layout.setSpacing(10)
        self.scroll.setWidget(content)
        splitter.addWidget(self.scroll)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([210, 1190])
        self.setCentralWidget(splitter)

        self.summary_section = Section("Overall Sigma Capability Summary", self.colors,
                                       [("Copy summary table", self.copy_summary),
                                        ("Sort by Ppk (lowest first)", lambda: self.sort_summary("Ppk"))])
        self.summary_model = SummaryModel(self.report, self.colors)
        self.summary_proxy = QSortFilterProxyModel()
        self.summary_proxy.setSourceModel(self.summary_model)
        self.summary_proxy.setSortRole(Qt.ItemDataRole.UserRole)
        self.summary_view = QTableView()
        self.summary_view.setModel(self.summary_proxy)
        self.summary_view.setSortingEnabled(True)
        self.summary_view.horizontalHeader().setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
        self.summary_proxy.sort(-1)  # keep the column order of the data until the user sorts
        self.summary_view.verticalHeader().setVisible(False)
        self.summary_view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.summary_view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.summary_view.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.summary_view.horizontalHeader().setStretchLastSection(True)
        self.summary_view.doubleClicked.connect(self._on_summary_double_clicked)
        self._fit_summary_height()
        self.summary_section.body_layout.addWidget(self.summary_view)
        self.content_layout.addWidget(self.summary_section)

        self.index_section = Section("Capability Index Plot", self.colors,
                                     [(f"Ppk goal {g:.2f}", (lambda g=g: self.set_goal(g))) for g in PPK_GOALS])
        self.index_plot = pg.PlotWidget()
        style_plot(self.index_plot, self.colors)
        self.index_plot.setFixedHeight(max(160, 30 * len(self.report.names()) + 70))
        self.index_section.body_layout.addWidget(self.index_plot)
        self.content_layout.addWidget(self.index_section)
        self._draw_index_plot()

        for name in self.report.names():
            sec = Section("", self.colors, [("Copy indices", lambda n=name: self.copy_indices(n))])
            self.detail_sections[name] = sec
            self._fill_detail(name)
            self.content_layout.addWidget(sec)
        self.content_layout.addStretch(1)
        self._build_outline()

    def _fit_summary_height(self):
        rows = self.summary_proxy.rowCount()
        self.summary_view.resizeRowsToContents()
        h = self.summary_view.horizontalHeader().sizeHint().height() + 26 * max(rows, 1) + 6
        self.summary_view.setFixedHeight(min(h, 420))

    def _build_outline(self):
        self.outline.clear()
        self.outline_items: Dict[str, QTreeWidgetItem] = {}
        top = QTreeWidgetItem(["Summary"])
        self.outline.addTopLevelItem(top)
        self.outline_items["__summary__"] = top
        idx = QTreeWidgetItem(["Capability Index Plot"])
        top.addChild(idx)
        self.outline_items["__index__"] = idx
        details = QTreeWidgetItem(["Individual Details"])
        self.outline.addTopLevelItem(details)
        for name in self.report.names():
            item = QTreeWidgetItem([name])
            item.setData(0, Qt.ItemDataRole.UserRole, name)
            details.addChild(item)
            self.outline_items[name] = item
        self.outline.expandAll()

    # -- index plot ---------------------------------------------------------
    def _draw_index_plot(self):
        p = self.index_plot
        p.clear()
        names = self.report.names()
        values = [self.report.variables[n].capability.ppk for n in names]
        values = [0.0 if v is None else float(v) for v in values]
        brushes = [pg.mkBrush(self.colors["bar_low"] if v < self.report.goal else self.colors["accent"]) for v in values]
        bars = pg.BarGraphItem(x0=0, y=list(range(len(names))), height=0.6, width=values, brushes=brushes,
                               pen=pg.mkPen(None))
        p.addItem(bars)
        goal = pg.InfiniteLine(pos=self.report.goal, angle=90,
                               pen=pg.mkPen(self.colors["dim"], width=1, style=Qt.PenStyle.DashLine),
                               label=f"goal {self.report.goal:.2f}",
                               labelOpts={"position": 0.95, "color": self.colors["dim"]})
        p.addItem(goal)
        for i, v in enumerate(values):
            t = pg.TextItem(f"{v:.2f}", color=self.colors["text"], anchor=(0, 0.5))
            t.setPos(max(v, 0) + 0.02, i)
            p.addItem(t)
        p.getAxis("left").setTicks([[(i, n) for i, n in enumerate(names)]])
        p.invertY(True)
        xmax = max([self.report.goal * 1.2] + [v * 1.15 for v in values])
        xmin = min([0.0] + [v * 1.15 for v in values])
        p.setXRange(xmin, xmax, padding=0)
        p.setYRange(-0.6, len(names) - 0.4, padding=0)
        p.setLabel("bottom", "Ppk")
        self.index_bars = bars
        self.index_goal_line = goal

    # -- detail sections ------------------------------------------------------
    def _fill_detail(self, name: str):
        sec = self.detail_sections[name]
        sec.clear()
        r = self.report.variables[name]
        cap, fit = r.capability, r.fit
        sec.set_title(f"{name} ({fit.name}) Capability" + ("  ·  approx." if fit.approximate else ""))

        row = QHBoxLayout()
        plot = pg.PlotWidget()
        style_plot(plot, self.colors)
        plot.setMinimumHeight(260)
        plot.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self._draw_histogram(plot, name)
        row.addWidget(plot, 3)

        side = QVBoxLayout()
        idx_rows = [("Ppk", cap.ppk), ("Ppl", cap.ppl), ("Ppu", cap.ppu), ("Pp", cap.pp), ("Cpm", cap.cpm)]
        if fit.key == "normal":
            idx_rows += [("Cpk (within)", cap.cpk), ("Cpl (within)", cap.cpl), ("Cpu (within)", cap.cpu),
                         ("Cp (within)", cap.cp)]
        indices = small_table(["Index", "Estimate"], [[k, fmt(v)] for k, v in idx_rows])
        side.addWidget(indices)
        non_rows = [["Below LSL", fmt(cap.observed_below, 4), fmt(cap.expected_below, 4)],
                    ["Above USL", fmt(cap.observed_above, 4), fmt(cap.expected_above, 4)],
                    ["Total outside", fmt(cap.observed_outside, 4), fmt(cap.expected_outside, 4)]]
        side.addWidget(small_table(["Portion", "Observed %", "Expected %"], non_rows))
        info = QLabel(f"N {cap.n} · Mean {fmt_g(cap.mean)} · Std Dev {fmt_g(cap.std)}\n"
                      f"Parameters: {fit.params_text(6)}"
                      + (f"\nWithin sigma (moving range): {fmt_g(cap.within_sigma)}" if cap.within_sigma else "")
                      + ("\napprox.: JMP does not publish this estimator; confirm in JMP." if fit.approximate else ""))
        info.setObjectName("dim")
        info.setWordWrap(True)
        side.addWidget(info)
        side.addStretch(1)
        side_w = QWidget()
        side_w.setLayout(side)
        side_w.setMinimumWidth(300)
        row.addWidget(side_w, 2)
        holder = QWidget()
        holder.setLayout(row)
        sec.body_layout.addWidget(holder)

        cmp_label = QLabel("Compare distributions — click a row to use that distribution")
        cmp_label.setStyleSheet("font-weight:600;")
        sec.body_layout.addWidget(cmp_label)
        table = QTableWidget(len(r.fits), 4)
        table.setHorizontalHeaderLabels(["", "Distribution", "AICc", "Ppk"])
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        for i, f in enumerate(r.fits):
            ppk = r.capability_for(f.key).ppk
            cells = ["", f.name + (" (approx.)" if f.approximate else ""), f"{f.aicc:.3f}", fmt(ppk)]
            for c, text in enumerate(cells):
                item = QTableWidgetItem(text)
                item.setData(Qt.ItemDataRole.UserRole, f.key)
                if c >= 2:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if c == 0 and f.key == r.selected:
                    item.setIcon(icons.icon("circle-check", QColor(self.colors["accent"])))
                    item.setToolTip("In use")
                table.setItem(i, c, item)
        hh = table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        table.resizeRowsToContents()
        table.setFixedHeight(hh.sizeHint().height() + sum(table.rowHeight(i) for i in range(table.rowCount())) + 4)
        table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        table.cellClicked.connect(lambda row_i, _c, n=name, t=table: self.select_distribution(
            n, t.item(row_i, 1).data(Qt.ItemDataRole.UserRole)))
        self.compare_tables[name] = table
        sec.body_layout.addWidget(table)

    def _draw_histogram(self, plot: pg.PlotWidget, name: str):
        r = self.report.variables[name]
        x = r.values
        specs = [v for v in (r.lsl, r.usl, r.target) if v is not None]
        lo, hi = min([x.min()] + specs), max([x.max()] + specs)
        pad = (hi - lo) * 0.06 or 1.0
        lo, hi = lo - pad, hi + pad
        bins = int(np.clip(np.sqrt(len(x)) * 1.5, 10, 40))
        span = (x.max() - x.min()) or 1.0  # bins cover the data; the axis also covers the limits
        counts, edges = np.histogram(x, bins=bins, range=(x.min() - span * 0.01, x.max() + span * 0.01))
        width = edges[1] - edges[0]
        dens = counts / (len(x) * width)
        plot.addItem(pg.BarGraphItem(x=(edges[:-1] + edges[1:]) / 2, height=dens, width=width * 0.94,
                                     brush=pg.mkBrush(self.colors["bar"]), pen=pg.mkPen(None)))
        xs = np.linspace(lo, hi, 400)
        ys = np.asarray(r.fit.pdf(xs), dtype=float)
        plot.plot(xs, np.where(np.isfinite(ys), ys, np.nan), pen=pg.mkPen(self.colors["accent"], width=2))
        for label, value, color, style in (("LSL", r.lsl, self.colors["spec"], Qt.PenStyle.DashLine),
                                           ("Target", r.target, self.colors["target"], Qt.PenStyle.DotLine),
                                           ("USL", r.usl, self.colors["spec"], Qt.PenStyle.DashLine)):
            if value is None:
                continue
            plot.addItem(pg.InfiniteLine(pos=value, angle=90, pen=pg.mkPen(color, width=1.5, style=style),
                                         label=label, labelOpts={"position": 0.93, "color": color}))
        ymax = max(float(np.nanmax(dens)), float(np.nanmax(np.where(np.isfinite(ys), ys, 0)))) * 1.12
        plot.setXRange(lo, hi, padding=0)
        plot.setYRange(0, ymax if ymax > 0 else 1, padding=0)
        plot.setLabel("bottom", name)

    # -- actions ------------------------------------------------------------
    def select_distribution(self, name: str, key: str):
        if key is None or key == self.report.variables[name].selected:
            return
        self.report.select_distribution(name, key)
        self._fill_detail(name)
        self.summary_model.refresh()
        self._draw_index_plot()
        self.statusBar().showMessage(f"{name}: distribution set to {self.report.variables[name].distribution_label}", 6000)

    def set_goal(self, goal: float):
        self.report.goal = float(goal)
        if self.goal_box.currentData() != goal:
            self.goal_box.blockSignals(True)
            self.goal_box.setCurrentIndex(PPK_GOALS.index(goal))
            self.goal_box.blockSignals(False)
        self.summary_model.refresh()
        self._draw_index_plot()

    def sort_summary(self, column: str = "Ppk"):
        col = ReportModel.SUMMARY_COLUMNS.index(column)
        self.summary_view.sortByColumn(col, Qt.SortOrder.AscendingOrder)

    def copy_summary(self):
        QGuiApplication.clipboard().setText(self.report.summary_tsv())
        self.statusBar().showMessage("Summary table copied — paste into Excel", 4000)

    def copy_indices(self, name: str):
        c = self.report.variables[name].capability
        rows = [("Ppk", c.ppk), ("Ppl", c.ppl), ("Ppu", c.ppu), ("Pp", c.pp), ("Cpm", c.cpm), ("Cpk", c.cpk),
                ("Expected % Outside", c.expected_outside), ("Observed % Outside", c.observed_outside)]
        QGuiApplication.clipboard().setText("\n".join(f"{k}\t{'' if v is None else v}" for k, v in rows))
        self.statusBar().showMessage(f"{name} indices copied", 4000)

    def export_excel(self, path: str) -> str:
        from src.core.pc_calculator import ProcessCapabilityCalculator
        out = ProcessCapabilityCalculator(self.report.jmp_version).generate_excel_report(self.report.excel_results(), path)
        if out:
            self.statusBar().showMessage(f"Excel report written: {out}", 8000)
        return out

    def _export_excel_dialog(self):
        base = os.path.splitext(self.source_name or "report")[0]
        default = f"PC_Report_{base}_{datetime.now():%Y%m%d_%H%M%S}.xlsx"
        if self.source_path:
            default = os.path.join(os.path.dirname(self.source_path), default)
        path, _ = QFileDialog.getSaveFileName(self, "Export Excel report", default, "Excel (*.xlsx)")
        if path:
            self.export_excel(path)

    def _set_all_details(self, expanded: bool):
        for sec in self.detail_sections.values():
            sec.set_expanded(expanded)

    def scroll_to(self, key: str):
        target = {"__summary__": self.summary_section, "__index__": self.index_section}.get(key) \
            or self.detail_sections.get(key)
        if target is None:
            return
        target.set_expanded(True)
        QApplication.processEvents()
        self.scroll.verticalScrollBar().setValue(target.pos().y() - 6)

    def _on_outline_clicked(self, item: QTreeWidgetItem, _column: int):
        for key, it in self.outline_items.items():
            if it is item:
                self.scroll_to(key)
                return

    def _on_summary_double_clicked(self, index):
        src = self.summary_proxy.mapToSource(index)
        self.scroll_to(self.summary_model.rows[src.row()][0])
