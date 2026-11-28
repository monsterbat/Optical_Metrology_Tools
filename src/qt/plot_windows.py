"""Box plot and correlation windows (PySide6 + matplotlib).

Both windows take a snapshot of the data and the spec limits when they open,
draw with report_render (the same figures that go into the exported files)
and show the numbers behind the plot in a table under it.
"""

from __future__ import annotations

import math
import os
import re
from typing import Callable, Dict, List, Optional, Sequence, Tuple

import pandas as pd
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg, NavigationToolbar2QT
from matplotlib.figure import Figure
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QFormLayout, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QPushButton, QScrollArea, QSplitter,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from src.qt import icons
from src.qt import report_render as rr
from src.qt.theme import fmt_g

Spec = Tuple[Optional[float], Optional[float], Optional[float]]
BOX_MODES = [("Capability (normalized to spec)", "normalized"), ("One variable", "single"),
             ("Each variable", "multiple")]
MAX_PANELS = 24
SAVE_FILTER = "PNG image (*.png);;PDF (*.pdf);;SVG (*.svg)"


def snapshot_specs(names: Sequence[str], spec: Callable[[str], Spec]) -> Dict[str, Spec]:
    return {n: spec(n) for n in names}


class PlotToolbar(NavigationToolbar2QT):
    """matplotlib's zoom/pan toolbar, cut down to navigation and drawn with Lucide icons.

    Saving goes through the window's own Save plot button, so the toolbar's save,
    subplot and axis-editor buttons are left out."""

    toolitems = [t for t in NavigationToolbar2QT.toolitems if t[0] in ("Home", "Back", "Forward")] + \
        [(None, None, None, None)] + [t for t in NavigationToolbar2QT.toolitems if t[0] in ("Pan", "Zoom")]
    LUCIDE = {"home": "house", "back": "arrow-left", "forward": "arrow-right", "pan": "move", "zoom": "zoom-in"}

    def __init__(self, canvas, parent, color: QColor):
        super().__init__(canvas, parent)
        for key, name in self.LUCIDE.items():
            if key in self._actions:
                self._actions[key].setIcon(icons.icon(name, color, 18))


class FigurePane(QWidget):
    """A matplotlib canvas with its zoom/pan toolbar; the figure can be swapped."""

    def __init__(self, color: QColor = QColor("#1d1f24")):
        super().__init__()
        self.color = color
        self.layout_ = QVBoxLayout(self)
        self.layout_.setContentsMargins(0, 0, 0, 0)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.canvas: Optional[FigureCanvasQTAgg] = None
        self.toolbar: Optional[NavigationToolbar2QT] = None
        self.figure: Optional[Figure] = None
        self.layout_.addWidget(self.scroll)

    def set_figure(self, fig: Figure, min_height: int = 0):
        if self.toolbar is not None:
            self.layout_.removeWidget(self.toolbar)
            self.toolbar.deleteLater()
        self.figure = fig
        self.canvas = FigureCanvasQTAgg(fig)
        self.canvas.setMinimumHeight(min_height)
        self.scroll.setWidget(self.canvas)
        self.toolbar = PlotToolbar(self.canvas, self, self.color)
        self.layout_.insertWidget(0, self.toolbar)
        self.canvas.draw_idle()

    def save(self, path: str, dpi: int = 150) -> str:
        self.figure.savefig(path, dpi=dpi)
        return path


def stats_table(headers: Sequence[str]) -> QTableWidget:
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(list(headers))
    t.verticalHeader().setVisible(False)
    t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    t.horizontalHeader().setStretchLastSection(True)
    return t


def fill_table(t: QTableWidget, rows: Sequence[Sequence[str]]):
    t.setRowCount(len(rows))
    for r, row in enumerate(rows):
        for c, text in enumerate(row):
            item = QTableWidgetItem(text)
            if c > 0:
                item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            t.setItem(r, c, item)


def _cell(v) -> str:
    return "-" if v is None else fmt_g(v)


class _PlotWindow(QMainWindow):
    def __init__(self, title: str, colors: Dict[str, str], source_name: str, source_path: Optional[str]):
        super().__init__()
        self.colors = colors
        self.source_name = source_name
        self.source_path = source_path
        self.setWindowTitle(title + (f" — {source_name}" if source_name else ""))
        self.pane = FigurePane(QColor(colors["text"]))

    def _button(self, icon_name: Optional[str], text: str, slot) -> QPushButton:
        b = QPushButton(text)
        if icon_name:
            b.setIcon(icons.icon(icon_name, QColor(self.colors["text"])))
        b.clicked.connect(slot)
        return b

    def save_plot(self, path: str) -> str:
        out = self.pane.save(path)
        self.statusBar().showMessage(f"Plot saved: {out}", 8000)
        return out

    def _save_dialog(self, stem: str):
        default = f"{stem}.png"
        if self.source_path:
            default = os.path.join(os.path.dirname(self.source_path), default)
        path, _ = QFileDialog.getSaveFileName(self, "Save plot", default, SAVE_FILTER)
        if path:
            self.save_plot(path)

    def _copy_rows(self, headers: Sequence[str], rows: Sequence[Sequence[str]]):
        QGuiApplication.clipboard().setText("\n".join("\t".join(r) for r in [list(headers)] + [list(x) for x in rows]))
        self.statusBar().showMessage("Statistics copied — paste into Excel", 4000)


# ---------------------------------------------------------------------------
# Box plot
# ---------------------------------------------------------------------------

class BoxPlotWindow(_PlotWindow):
    STAT_HEADERS = ("Variable", "N", "Mean", "Median", "Std Dev", "Min", "Max", "LSL", "USL", "Out of spec %")

    def __init__(self, data: pd.DataFrame, variables: Sequence[str], spec: Callable[[str], Spec],
                 colors: Dict[str, str], source_name: str = "", source_path: Optional[str] = None):
        super().__init__("Box Plot", colors, source_name, source_path)
        self.variables = [v for v in variables if v in data.columns]
        self.data = data[self.variables].copy()
        self.specs = snapshot_specs(self.variables, spec)
        self.notes: List[str] = []
        self.resize(1300, 860)

        side = QWidget()
        side.setMinimumWidth(250)
        side.setMaximumWidth(320)
        sl = QVBoxLayout(side)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search variables")
        self.search.textChanged.connect(self._filter)
        sl.addWidget(self.search)
        self.list = QListWidget()
        for name in self.variables:
            item = QListWidgetItem(name)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked)
            self.list.addItem(item)
        self.list.itemChanged.connect(lambda _i: self.redraw())
        self.list.currentItemChanged.connect(lambda *_: self.mode() == "single" and self.redraw())
        sl.addWidget(self.list, 1)
        row = QHBoxLayout()
        row.addWidget(self._button(None, "All", lambda: self.set_checked(self.variables)))
        row.addWidget(self._button(None, "None", lambda: self.set_checked([])))
        sl.addLayout(row)
        form = QFormLayout()
        self.mode_box = QComboBox()
        for label, key in BOX_MODES:
            self.mode_box.addItem(label, key)
        both = [v for v in self.variables if None not in self.specs[v][:2]]
        self.mode_box.setCurrentIndex(0 if len(both) >= 2 else 1)
        self.mode_box.currentIndexChanged.connect(lambda _i: self.redraw())
        form.addRow("Layout", self.mode_box)
        self.orient_box = QComboBox()
        self.orient_box.addItems(["Vertical", "Horizontal"])
        self.orient_box.currentIndexChanged.connect(lambda _i: self.redraw())
        form.addRow("Orientation", self.orient_box)
        sl.addLayout(form)
        self.violin_box = QCheckBox("Violin outline")
        self.violin_box.setChecked(True)
        self.violin_box.toggled.connect(lambda _b: self.redraw())
        self.stats_box = QCheckBox("Statistics on the plot")
        self.stats_box.setChecked(True)
        self.stats_box.toggled.connect(lambda _b: self.redraw())
        sl.addWidget(self.violin_box)
        sl.addWidget(self.stats_box)
        sl.addWidget(self._button("file-down", "Save plot…", lambda: self._save_dialog("box_plot")))
        sl.addWidget(self._button("copy", "Copy statistics", self.copy_stats))
        self.note_label = QLabel()
        self.note_label.setWordWrap(True)
        self.note_label.setObjectName("warn")
        sl.addWidget(self.note_label)

        right = QSplitter(Qt.Orientation.Vertical)
        right.addWidget(self.pane)
        self.table = stats_table(self.STAT_HEADERS)
        right.addWidget(self.table)
        right.setSizes([620, 200])
        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(side)
        split.addWidget(right)
        split.setStretchFactor(1, 1)
        self.setCentralWidget(split)
        if self.variables:
            self.list.setCurrentRow(0)
        self.redraw()

    # -- state ------------------------------------------------------------------
    def mode(self) -> str:
        return self.mode_box.currentData()

    def set_mode(self, mode: str):
        self.mode_box.setCurrentIndex([k for _l, k in BOX_MODES].index(mode))

    def checked(self) -> List[str]:
        return [self.list.item(i).text() for i in range(self.list.count())
                if self.list.item(i).checkState() == Qt.CheckState.Checked]

    def set_checked(self, names: Sequence[str]):
        names = set(names)
        self.list.blockSignals(True)
        for i in range(self.list.count()):
            it = self.list.item(i)
            it.setCheckState(Qt.CheckState.Checked if it.text() in names else Qt.CheckState.Unchecked)
        self.list.blockSignals(False)
        self.redraw()

    def _filter(self, text: str):
        text = text.strip().lower()
        for i in range(self.list.count()):
            it = self.list.item(i)
            it.setHidden(bool(text) and text not in it.text().lower())

    def plotted(self) -> List[str]:
        if self.mode() == "single":
            cur = self.list.currentItem()
            return [cur.text()] if cur is not None else self.checked()[:1]
        return self.checked()

    # -- drawing ----------------------------------------------------------------
    def stats_rows(self) -> List[List[str]]:
        rows = []
        for name in self.plotted():
            lsl, usl, _t = self.specs[name]
            x = pd.to_numeric(self.data[name], errors="coerce").dropna().to_numpy(float)
            if len(x) == 0:
                continue
            s = rr.box_stats(x, lsl, usl)
            rows.append([name, str(s["N"]), _cell(s["Mean"]), _cell(s["Median"]), _cell(s["Std Dev"]),
                         _cell(s["Min"]), _cell(s["Max"]), _cell(lsl), _cell(usl), f"{s['Out of spec %']:.2f}"])
        return rows

    def redraw(self):
        names = self.plotted()
        mode = self.mode()
        self.stats_box.setEnabled(mode == "single")  # the on-plot statistics box only fits a single variable
        self.violin_box.setEnabled(mode != "normalized")
        notes = []
        if mode != "single" and len(names) > MAX_PANELS:
            notes.append(f"showing the first {MAX_PANELS} of {len(names)} checked variables")
            names = names[:MAX_PANELS]
        fig, more = rr.box_figure(self.data, names, lambda n: self.specs.get(n, (None, None, None)), mode=mode,
                                  vertical=self.orient_box.currentIndex() == 0, violin=self.violin_box.isChecked(),
                                  show_stats=self.stats_box.isChecked())
        self.notes = notes + [m for m in more if not m.startswith("single mode")]
        rows = math.ceil(len(names) / 3) if mode == "multiple" and names else 1
        self.pane.set_figure(fig, min_height=280 * rows if rows > 2 else 0)
        self.note_label.setText("\n".join(self.notes))
        fill_table(self.table, self.stats_rows())
        self.statusBar().showMessage(f"{len(names)} variable(s) · {self.mode_box.currentText()}")

    def copy_stats(self):
        self._copy_rows(self.STAT_HEADERS, self.stats_rows())


# ---------------------------------------------------------------------------
# Correlation
# ---------------------------------------------------------------------------

def chromaticity_pair(names: Sequence[str]) -> Optional[Tuple[str, str]]:
    """First pair of columns that differ only by a trailing x / y (CIE chromaticity style)."""
    pool = set(names)
    for n in names:
        if re.search(r"(^|[_\s.\-])x$", n, re.IGNORECASE):
            other = n[:-1] + ("y" if n[-1] == "x" else "Y")
            if other in pool:
                return n, other
    return None


class CorrelationWindow(_PlotWindow):
    STAT_LABELS = (("N", "n"), ("Correlation (r)", "correlation"), ("R²", "r_squared"), ("Slope", "slope"),
                   ("Intercept", "intercept"), ("p-value (slope)", "p_value"), ("Std error (slope)", "std_err"),
                   ("X mean", "x_mean"), ("X std dev", "x_std"), ("Y mean", "y_mean"), ("Y std dev", "y_std"))

    def __init__(self, data: pd.DataFrame, variables: Sequence[str], spec: Callable[[str], Spec],
                 colors: Dict[str, str], source_name: str = "", source_path: Optional[str] = None):
        super().__init__("Correlation", colors, source_name, source_path)
        self.variables = [v for v in variables if v in data.columns]
        self.data = data[self.variables].copy()
        self.specs = snapshot_specs(self.variables, spec)
        self.resize(1250, 880)

        side = QWidget()
        side.setMinimumWidth(250)
        side.setMaximumWidth(320)
        sl = QVBoxLayout(side)
        form = QFormLayout()
        self.x_box = QComboBox()
        self.y_box = QComboBox()
        for b in (self.x_box, self.y_box):
            b.addItems(self.variables)
            b.currentIndexChanged.connect(lambda _i: self.redraw())
        form.addRow("X", self.x_box)
        form.addRow("Y", self.y_box)
        sl.addLayout(form)
        sl.addWidget(self._button(None, "Swap X and Y", self.swap))
        self.spec_check = QCheckBox("Spec limits (box when both have LSL and USL)")
        self.fit_check = QCheckBox("Fit line and R²")
        self.hist_check = QCheckBox("Marginal histograms")
        for c in (self.spec_check, self.fit_check, self.hist_check):
            c.setChecked(True)
            c.toggled.connect(lambda _b: self.redraw())
            sl.addWidget(c)
        sl.addWidget(self._button("file-down", "Save plot…", lambda: self._save_dialog(
            f"correlation_{self.x_box.currentText()}_{self.y_box.currentText()}")))
        sl.addWidget(self._button("copy", "Copy statistics", self.copy_stats))
        self.stat_view = stats_table(("Statistic", "Value"))
        sl.addWidget(self.stat_view, 1)
        self.note_label = QLabel()
        self.note_label.setWordWrap(True)
        self.note_label.setObjectName("warn")
        sl.addWidget(self.note_label)

        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(side)
        split.addWidget(self.pane)
        split.setStretchFactor(1, 1)
        self.setCentralWidget(split)

        pair = chromaticity_pair(self.variables)
        x, y = pair if pair else (self.variables[:2] + [None, None])[:2]
        self.set_xy(x, y)

    def set_xy(self, x: Optional[str], y: Optional[str]):
        for box, name in ((self.x_box, x), (self.y_box, y)):
            box.blockSignals(True)
            if name in self.variables:
                box.setCurrentIndex(self.variables.index(name))
            box.blockSignals(False)
        self.redraw()

    def swap(self):
        self.set_xy(self.y_box.currentText(), self.x_box.currentText())

    def xy(self) -> Tuple[str, str]:
        return self.x_box.currentText(), self.y_box.currentText()

    def stats(self) -> Dict[str, float]:
        x, y = self.xy()
        return rr.correlation_stats(self.data, x, y) if x and y else {"n": 0}

    def stats_rows(self) -> List[List[str]]:
        s = self.stats()
        return [[label, str(s[k]) if k == "n" else _cell(s.get(k))] for label, k in self.STAT_LABELS if k in s]

    def redraw(self):
        x, y = self.xy()
        if not x or not y:
            fig = rr._fig(8, 6)
            fig.add_subplot().text(0.5, 0.5, "Needs at least two numeric variables", ha="center", va="center")
            self.pane.set_figure(fig)
            self.note_label.setText("Needs at least two numeric variables")
            return
        fig = rr.correlation_figure(self.data, x, y, lambda n: self.specs.get(n, (None, None, None)),
                                    show_spec=self.spec_check.isChecked(), show_fit=self.fit_check.isChecked(),
                                    show_hist=self.hist_check.isChecked())
        self.pane.set_figure(fig)
        s = self.stats()
        notes = []
        if x == y:
            notes.append("X and Y are the same column")
        if "slope" not in s:
            notes.append("no fit line: needs at least 3 rows with both values and more than one X value")
        self.note_label.setText("\n".join(notes))
        fill_table(self.stat_view, self.stats_rows())
        self.statusBar().showMessage(f"{x} vs {y} · {s.get('n', 0)} rows with both values")

    def copy_stats(self):
        self._copy_rows(("Statistic", "Value"), self.stats_rows())
