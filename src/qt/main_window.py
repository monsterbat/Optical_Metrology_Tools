"""Main window (PySide6): one window from opening a file to the capability report.

Toolbar with the common actions, a step panel on the left that shows what has
been done, the data grid in the middle (with tabs for spec limits, excluded
rows and the log), and a column panel on the right where the selected
column's spec limits and distribution are edited. All state lives in
WorkspaceModel; this module only draws it.
"""

from __future__ import annotations

import os
import threading
from datetime import datetime
from typing import Dict, List, Optional

import numpy as np
import pandas as pd
import pyqtgraph as pg
from PySide6.QtCore import QAbstractTableModel, QModelIndex, QObject, Qt, QThread, Signal, Slot
from PySide6.QtGui import QAction, QColor, QFont, QGuiApplication, QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog,
    QFormLayout, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QProgressDialog, QPushButton, QSpinBox,
    QSplitter,
    QStyledItemDelegate, QTableView, QTabWidget, QToolBar, QToolButton, QVBoxLayout, QWidget,
)

from src.core import capability_engine as ce
from src.io import google_drive, jsl_scripts
from src.io.presets import PresetStore
from src.qt import icons
from src.qt.plot_windows import BoxPlotWindow, CorrelationWindow
from src.qt.report_model import DEFAULT_GOAL, ReportCancelled
from src.qt.report_window import CapabilityReportWindow
from src.qt.theme import fmt_g
from src.qt.workspace_model import WorkspaceModel

DIST_CHOICES = [("Best Fit", None)] + [(ce.DISPLAY_NAMES[k], k) for k in ce.BEST_FIT_ORDER_19]


class ReportJob(QObject):
    """Builds a ReportModel in a worker thread and reports progress per variable.

    cancel() only sets a flag (called from the window's thread); the build checks it
    before each variable, so a cancel takes effect when the current variable is done."""

    progressed = Signal(int, int, str)
    done = Signal(object)    # the ReportModel, or None when cancelled
    failed = Signal(str)

    def __init__(self, build):
        super().__init__()
        self._build = build
        self._stop = threading.Event()

    def cancel(self):
        self._stop.set()

    def run(self):
        try:
            report = self._build(self._tick)
        except ReportCancelled:
            self.done.emit(None)
            return
        except Exception as e:  # shown to the user; the window keeps working
            self.failed.emit(str(e))
            return
        self.done.emit(report)

    def _tick(self, i: int, n: int, name: str) -> bool:
        self.progressed.emit(i, n, name)
        return not self._stop.is_set()


class DataFrameModel(QAbstractTableModel):
    """Read-only table over a DataFrame; the index is shown as the row number."""

    def __init__(self, df: Optional[pd.DataFrame] = None, dim_columns=(), colors=None):
        super().__init__()
        self.df = df if df is not None else pd.DataFrame()
        self.dim_columns = set(dim_columns)
        self.colors = colors or {}

    def set_frame(self, df: Optional[pd.DataFrame], dim_columns=()):
        self.beginResetModel()
        self.df = df if df is not None else pd.DataFrame()
        self.dim_columns = set(dim_columns)
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.df)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.df.columns)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if orientation == Qt.Orientation.Horizontal:
            return str(self.df.columns[section])
        return str(self.df.index[section])

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        value = self.df.iat[index.row(), index.column()]
        if role == Qt.ItemDataRole.DisplayRole:
            if isinstance(value, (float, np.floating)):
                return "" if pd.isna(value) else f"{value:.6g}"
            return "" if pd.isna(value) else str(value)
        if role == Qt.ItemDataRole.TextAlignmentRole and isinstance(value, (int, float, np.number)):
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if role == Qt.ItemDataRole.ForegroundRole and self.df.columns[index.column()] in self.dim_columns:
            return QColor(self.colors.get("dim", "#888888"))
        return None


def table_view(model: QAbstractTableModel) -> QTableView:
    v = QTableView()
    v.setModel(model)
    v.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    v.setAlternatingRowColors(True)
    v.horizontalHeader().setDefaultSectionSize(110)
    v.verticalHeader().setDefaultSectionSize(22)
    v.horizontalHeader().setResizeContentsPrecision(60)  # size columns from the first rows only
    return v


# ---------------------------------------------------------------------------
# Panels and dialogs
# ---------------------------------------------------------------------------

class StepsPanel(QWidget):
    """Five fixed step boxes, updated in place."""

    NAMES = ("Data", "Variables", "Clean", "Spec limits", "Analyze")

    def __init__(self, colors: Dict[str, str]):
        super().__init__()
        self.colors = colors
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 10, 8, 10)
        lay.setSpacing(6)
        self.setMinimumWidth(190)
        self.rows: Dict[str, tuple] = {}
        bold = QFont()
        bold.setBold(True)
        for name in self.NAMES:
            box = QFrame()
            g = QGridLayout(box)
            g.setContentsMargins(8, 6, 8, 6)
            g.setHorizontalSpacing(6)
            ic = QLabel()
            title = QLabel(name)
            title.setFont(bold)
            detail = QLabel("")
            detail.setObjectName("dim")
            detail.setWordWrap(True)
            g.addWidget(ic, 0, 0)
            g.addWidget(title, 0, 1)
            g.addWidget(detail, 1, 1)
            g.setColumnStretch(1, 1)
            lay.addWidget(box)
            self.rows[name] = (box, ic, title, detail)
        lay.addStretch(1)

    def show_steps(self, steps):
        for step in steps:
            box, ic, _title, detail = self.rows[step.name]
            box.setObjectName("stepDone" if step.done else "stepTodo")
            box.style().unpolish(box)
            box.style().polish(box)
            color = self.colors["accent"] if step.done else self.colors["dim"]
            ic.setPixmap(icons.icon("circle-check" if step.done else "circle-dashed", QColor(color)).pixmap(16, 16))
            detail.setText(step.detail)

    def detail_text(self, name: str) -> str:
        return self.rows[name][3].text()

    def is_done(self, name: str) -> bool:
        return self.rows[name][0].objectName() == "stepDone"


class ColumnPanel(QWidget):
    """Selected column: distribution sketch, statistics, spec limits, distribution, include."""

    def __init__(self, window: "MainWindow"):
        super().__init__()
        self.window = window
        self.colors = window.colors
        self.column: Optional[str] = None
        self.setMinimumWidth(250)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        self.title = QLabel("No column selected")
        f = QFont()
        f.setBold(True)
        self.title.setFont(f)
        self.title.setWordWrap(True)
        lay.addWidget(self.title)
        self.plot = pg.PlotWidget()
        self.plot.setBackground(self.colors["base"])
        self.plot.hideAxis("left")
        self.plot.getAxis("bottom").setTextPen(pg.mkPen(self.colors["dim"]))
        self.plot.getAxis("bottom").setPen(pg.mkPen(self.colors["line"]))
        self.plot.setMenuEnabled(False)
        self.plot.setMouseEnabled(False, False)
        self.plot.setFixedHeight(110)
        lay.addWidget(self.plot)
        self.stats = QLabel("")
        self.stats.setObjectName("dim")
        self.stats.setWordWrap(True)
        lay.addWidget(self.stats)
        self.include = QCheckBox("Include in analysis")
        self.include.toggled.connect(self._include_toggled)
        lay.addWidget(self.include)

        spec_title = QLabel("Spec limits")
        spec_title.setFont(f)
        lay.addWidget(spec_title)
        form = QFormLayout()
        self.lsl, self.target, self.usl = QLineEdit(), QLineEdit(), QLineEdit()
        for w in (self.lsl, self.target, self.usl):
            w.setPlaceholderText("none")
            w.setAlignment(Qt.AlignmentFlag.AlignRight)
            w.returnPressed.connect(self.apply_spec)
        form.addRow("LSL", self.lsl)
        form.addRow("Target", self.target)
        form.addRow("USL", self.usl)
        lay.addLayout(form)
        self.apply_button = QPushButton("Apply limits")
        self.apply_button.clicked.connect(self.apply_spec)
        lay.addWidget(self.apply_button)
        self.error = QLabel("")
        self.error.setStyleSheet(f"color:{self.colors['warn']};font-weight:600;")
        self.error.setWordWrap(True)
        lay.addWidget(self.error)

        dist_title = QLabel("Distribution")
        dist_title.setFont(f)
        lay.addWidget(dist_title)
        self.dist = QComboBox()
        for label, key in DIST_CHOICES:
            self.dist.addItem(label, key)
        self.dist.currentIndexChanged.connect(self._dist_changed)
        lay.addWidget(self.dist)
        note = QLabel("Best Fit picks the lowest AICc, as JMP does.")
        note.setObjectName("dim")
        note.setWordWrap(True)
        lay.addWidget(note)
        lay.addStretch(1)
        self.show_column(None)

    def show_column(self, name: Optional[str]):
        model = self.window.model
        self.column = name
        self.error.setText("")
        if name is None or model.data is None or name not in model.data.columns:
            self.title.setText("No column selected")
            self.plot.setVisible(False)
            self.stats.setText("Click a column in the data table to see it here.")
            self.setEnabled(False)
            return
        self.setEnabled(True)
        self.plot.setVisible(True)
        self.title.setText(name)
        values = pd.to_numeric(model.data[name], errors="coerce").dropna().to_numpy(float)
        numeric = name in model.numeric_columns()
        self.plot.clear()
        if numeric and len(values):
            counts, edges = np.histogram(values, bins=int(np.clip(np.sqrt(len(values)), 5, 30)))
            self.plot.addItem(pg.BarGraphItem(x=(edges[:-1] + edges[1:]) / 2, height=counts,
                                              width=(edges[1] - edges[0]) * 0.92,
                                              brush=pg.mkBrush(self.colors["bar"]), pen=pg.mkPen(None)))
            lsl, usl, target = model.spec(name)
            for v, color in ((lsl, self.colors["spec"]), (usl, self.colors["spec"]), (target, self.colors["target"])):
                if v is not None:
                    self.plot.addItem(pg.InfiniteLine(pos=v, angle=90, pen=pg.mkPen(color, style=Qt.PenStyle.DashLine)))
            ignored = model.text_cells.get(name, 0)
            self.stats.setText(f"N {len(values)} · Mean {fmt_g(values.mean())} · Std Dev "
                               f"{fmt_g(values.std(ddof=1)) if len(values) > 1 else '-'}"
                               + (f"\n{ignored} text cell{'s' if ignored != 1 else ''} ignored" if ignored else ""))
        else:
            self.stats.setText("Not a numeric measurement column")
        for w in (self.include, self.lsl, self.target, self.usl, self.apply_button, self.dist):
            w.setEnabled(numeric)
        self.include.blockSignals(True)
        self.include.setChecked(name in model.variables)
        self.include.blockSignals(False)
        lsl, usl, target = model.spec(name)
        self.lsl.setText("" if lsl is None else f"{lsl:g}")
        self.target.setText("" if target is None else f"{target:g}")
        self.usl.setText("" if usl is None else f"{usl:g}")
        self.dist.blockSignals(True)
        key = model.distributions.get(name)
        self.dist.setCurrentIndex(next(i for i, (_l, k) in enumerate(DIST_CHOICES) if k == key))
        self.dist.blockSignals(False)

    @staticmethod
    def _number(text: str):
        text = text.strip()
        return None if text == "" else float(text)

    def apply_spec(self) -> bool:
        if self.column is None:
            return False
        try:
            lsl, target, usl = (self._number(w.text()) for w in (self.lsl, self.target, self.usl))
        except ValueError:
            self.error.setText("Limits must be numbers")
            return False
        try:
            self.window.model.set_spec(self.column, lsl, usl, target)
        except ValueError as e:
            self.error.setText(str(e))
            return False
        self.error.setText("")
        self.window.refresh()
        self.show_column(self.column)
        return True

    def _include_toggled(self, checked: bool):
        if self.column:
            self.window.model.set_included(self.column, checked)
            self.window.refresh()

    def _dist_changed(self, _index: int):
        if self.column:
            self.window.model.set_distribution(self.column, self.dist.currentData())
            self.window.refresh()


class SpecTableModel(QAbstractTableModel):
    """Editable spec limits: Variable | LSL | Target | USL | Distribution | Check."""

    COLUMNS = ("Variable", "LSL", "Target", "USL", "Distribution", "Check")
    EDITABLE = {"LSL", "Target", "USL", "Distribution"}

    def __init__(self, window: "MainWindow"):
        super().__init__()
        self.window = window
        self.all_numeric = False
        self.rows: List[dict] = []
        self.last_error = ""

    def reload(self):
        self.beginResetModel()
        m = self.window.model
        self.rows = m.spec_rows(self.all_numeric) if m.data is not None else []
        self.endResetModel()

    def names(self) -> List[str]:
        return [r["Variable"] for r in self.rows]

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.COLUMNS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return self.COLUMNS[section]
        return None

    def flags(self, index):
        f = Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled
        if self.COLUMNS[index.column()] in self.EDITABLE:
            f |= Qt.ItemFlag.ItemIsEditable
        return f

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row, col = self.rows[index.row()], self.COLUMNS[index.column()]
        value = row[col]
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole):
            if col == "Distribution":
                return ce.DISPLAY_NAMES.get(value, "Best Fit") if role == Qt.ItemDataRole.DisplayRole else value
            if col in ("LSL", "Target", "USL"):
                return "" if value is None else f"{value:g}"
            return str(value)
        if role == Qt.ItemDataRole.TextAlignmentRole and col in ("LSL", "Target", "USL"):
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if role == Qt.ItemDataRole.ForegroundRole and col == "Check" and value != "ok":
            return QColor(self.window.colors["warn" if value == "no limits" else "dim"])
        return None

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):
        if role != Qt.ItemDataRole.EditRole or not index.isValid():
            return False
        name, col = self.rows[index.row()]["Variable"], self.COLUMNS[index.column()]
        m = self.window.model
        try:
            if col == "Distribution":
                m.set_distribution(name, value or None)
            else:
                try:
                    number = m._cell_number(value)
                except ValueError:
                    raise ValueError("limits must be numbers") from None
                m.set_spec_field(name, col, number)
        except ValueError as e:
            self.last_error = f"{name}: {e}"
            self.window.spec_message(self.last_error, error=True)
            return False
        self.last_error = ""
        self.window.refresh(keep_spec_selection=True)
        return True


class DistributionDelegate(QStyledItemDelegate):
    def createEditor(self, parent, option, index):
        box = QComboBox(parent)
        for label, key in DIST_CHOICES:
            box.addItem(label, key)
        return box

    def setEditorData(self, editor, index):
        key = index.data(Qt.ItemDataRole.EditRole)
        editor.setCurrentIndex(next((i for i, (_l, k) in enumerate(DIST_CHOICES) if k == key), 0))

    def setModelData(self, editor, model, index):
        model.setData(index, editor.currentData(), Qt.ItemDataRole.EditRole)


class SpecTableView(QTableView):
    """Delete clears the selected limit cells; Cmd/Ctrl+V pastes from Excel."""

    def __init__(self, window: "MainWindow"):
        super().__init__()
        self.window = window

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and self.state() != QAbstractItemView.State.EditingState:
            self.window.clear_selected_specs()
            return
        if event.matches(QKeySequence.StandardKey.Paste):
            self.window.paste_specs()
            return
        super().keyPressEvent(event)


class SpecTab(QWidget):
    def __init__(self, window: "MainWindow"):
        super().__init__()
        c = QColor(window.colors["text"])
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        bar = QHBoxLayout()
        self.import_btn = QPushButton(icons.icon("folder-open", c), "Import from file")
        self.import_btn.clicked.connect(window.load_limits_dialog)
        self.save_btn = QPushButton(icons.icon("file-down", c), "Save as file")
        self.save_btn.clicked.connect(window.save_limits_dialog)
        self.paste_btn = QPushButton(icons.icon("copy", c), "Paste from Excel")
        self.paste_btn.clicked.connect(window.paste_specs)
        self.clear_btn = QPushButton("Clear all limits")
        self.clear_btn.clicked.connect(window.clear_all_specs)
        self.all_box = QCheckBox("Show all numeric columns")
        self.all_box.toggled.connect(window.set_spec_scope)
        for w in (self.import_btn, self.save_btn, self.paste_btn, self.clear_btn):
            bar.addWidget(w)
        bar.addStretch(1)
        bar.addWidget(self.all_box)
        lay.addLayout(bar)
        self.model = SpecTableModel(window)
        self.view = SpecTableView(window)
        self.view.setModel(self.model)
        self.view.setItemDelegateForColumn(SpecTableModel.COLUMNS.index("Distribution"), DistributionDelegate(self.view))
        self.view.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed
                                  | QAbstractItemView.EditTrigger.AnyKeyPressed)
        self.view.verticalHeader().setVisible(False)
        self.view.setAlternatingRowColors(True)
        hh = self.view.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        hh.setStretchLastSection(True)
        lay.addWidget(self.view)
        self.message = QLabel("Double-click a cell to edit. Paste a block copied from Excel "
                              "(Variable, LSL, Target, USL - with or without a header row), or a column of numbers "
                              "into the selected cell. Delete clears the selected cells.")
        self.message.setObjectName("dim")
        self.message.setWordWrap(True)
        lay.addWidget(self.message)


class VariablesDialog(QDialog):
    """Tick the analysis variables; presets save and restore a selection."""

    NO_PRESET = "Choose a preset…"

    def __init__(self, parent, columns: List[str], selected: List[str], store: Optional[PresetStore] = None):
        super().__init__(parent)
        self.setWindowTitle("Analysis variables")
        self.resize(460, 580)
        self.store = store
        lay = QVBoxLayout(self)
        if store is not None:
            self._build_presets(lay)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search columns")
        self.search.textChanged.connect(self._filter)
        lay.addWidget(self.search)
        self.list = QListWidget()
        for c in columns:
            item = QListWidgetItem(c)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if c in selected else Qt.CheckState.Unchecked)
            self.list.addItem(item)
        self.list.itemChanged.connect(self._count)
        lay.addWidget(self.list)
        row = QHBoxLayout()
        for text, fn in (("All", lambda: self._set_all(True)), ("None", lambda: self._set_all(False)),
                         ("Invert", self._invert)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
        row.addStretch(1)
        self.count = QLabel()
        row.addWidget(self.count)
        lay.addLayout(row)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self._count()

    def _items(self, visible_only=False):
        items = [self.list.item(i) for i in range(self.list.count())]
        return [i for i in items if not (visible_only and i.isHidden())]

    def _filter(self, text: str):
        for item in self._items():
            item.setHidden(text.lower() not in item.text().lower())

    def _set_all(self, checked: bool):
        for item in self._items(visible_only=True):
            item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)

    def _invert(self):
        for item in self._items(visible_only=True):
            item.setCheckState(Qt.CheckState.Unchecked if item.checkState() == Qt.CheckState.Checked
                               else Qt.CheckState.Checked)

    def _count(self, *_):
        self.count.setText(f"{len(self.selected())} selected")

    def selected(self) -> List[str]:
        return [i.text() for i in self._items() if i.checkState() == Qt.CheckState.Checked]

    # -- presets ------------------------------------------------------------
    def _build_presets(self, lay: QVBoxLayout):
        c = self.palette().color(self.foregroundRole())
        row = QHBoxLayout()
        row.addWidget(QLabel("Preset"))
        self.preset_box = QComboBox()
        self.preset_box.currentIndexChanged.connect(self._preset_chosen)
        row.addWidget(self.preset_box, 1)
        self.save_preset_button = QPushButton(icons.icon("bookmark-plus", c), "Save as…")
        self.save_preset_button.clicked.connect(self.save_preset_dialog)
        self.import_preset_button = QPushButton(icons.icon("upload", c), "Import…")
        self.import_preset_button.setToolTip("New preset from the first column of a CSV or Excel file")
        self.import_preset_button.clicked.connect(self.import_preset_dialog)
        self.delete_preset_button = QPushButton(icons.icon("trash-2", c), "Delete…")
        self.delete_preset_button.clicked.connect(self.delete_presets_dialog)
        for b in (self.save_preset_button, self.import_preset_button, self.delete_preset_button):
            row.addWidget(b)
        lay.addLayout(row)
        self.preset_note = QLabel(self.store.problem)
        self.preset_note.setObjectName("dim")
        self.preset_note.setWordWrap(True)
        lay.addWidget(self.preset_note)
        self._reload_presets()

    def _reload_presets(self, current: Optional[str] = None):
        self.preset_box.blockSignals(True)
        self.preset_box.clear()
        self.preset_box.addItem(self.NO_PRESET, None)
        for name in self.store.names():
            self.preset_box.addItem(name, name)
        self.preset_box.setCurrentIndex(max(self.preset_box.findData(current), 0) if current else 0)
        self.preset_box.blockSignals(False)
        self.delete_preset_button.setEnabled(bool(self.store.names()))

    def _preset_chosen(self, _index: int):
        name = self.preset_box.currentData()
        if name:
            self.apply_preset(name)

    def apply_preset(self, name: str) -> List[str]:
        """Tick exactly the preset's columns; returns the preset columns that are not in this data."""
        wanted = self.store.get(name)
        present = {i.text() for i in self._items()}
        for item in self._items():
            item.setCheckState(Qt.CheckState.Checked if item.text() in wanted else Qt.CheckState.Unchecked)
        missing = [n for n in wanted if n not in present]
        found = len(wanted) - len(missing)
        self.preset_note.setText(f"{name}: {found} of {len(wanted)} columns found"
                                 + (f"; not in this data: {', '.join(missing)}" if missing else ""))
        if self.preset_box.currentData() != name:
            self._reload_presets(name)
        return missing

    def save_preset(self, name: str) -> None:
        self.store.save(name, self.selected())
        self._reload_presets(name.strip())
        self.preset_note.setText(f"Saved preset {name.strip()} ({len(self.selected())} columns)")

    def import_preset(self, path: str) -> str:
        name, variables = self.store.import_file(path)
        self._reload_presets(name)
        self.apply_preset(name)
        return name

    def delete_presets(self, names: List[str]) -> int:
        n = self.store.delete(names)
        self._reload_presets()
        self.preset_note.setText(f"Deleted {n} preset{'s' if n != 1 else ''}")
        return n

    def save_preset_dialog(self):
        if not self.selected():
            self.preset_note.setText("Tick at least one column first")
            return
        name, ok = QInputDialog.getText(self, "Save preset", "Preset name:",
                                        text=self.preset_box.currentData() or "")
        if not ok or not name.strip():
            return
        if name.strip() in self.store.names() and QMessageBox.question(
                self, "Save preset", f"Replace the preset {name.strip()}?") != QMessageBox.StandardButton.Yes:
            return
        try:
            self.save_preset(name)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "Save preset", str(e))

    def import_preset_dialog(self):
        path, _ = QFileDialog.getOpenFileName(self, "Variable list", "", "CSV or Excel (*.csv *.xlsx *.xls)")
        if path:
            try:
                self.import_preset(path)
            except (OSError, ValueError) as e:
                QMessageBox.warning(self, "Import preset", str(e))

    def delete_presets_dialog(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("Delete presets")
        lay = QVBoxLayout(dlg)
        lst = QListWidget()
        for name in self.store.names():
            item = QListWidgetItem(name)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked)
            lst.addItem(item)
        lay.addWidget(lst)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        buttons.addButton("Delete", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        lay.addWidget(buttons)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            names = [lst.item(i).text() for i in range(lst.count()) if lst.item(i).checkState() == Qt.CheckState.Checked]
            if names:
                self.delete_presets(names)


class OutlierDialog(QDialog):
    """Quantile-range outliers with a live preview of the rows that would go."""

    def __init__(self, parent, model: WorkspaceModel, colors):
        super().__init__(parent)
        self.model = model
        self.setWindowTitle("Exclude outliers")
        self.resize(640, 460)
        lay = QVBoxLayout(self)
        intro = QLabel("Rows are excluded when a selected variable lies more than Q times the inter-quantile "
                       "range beyond the lower or upper tail quantile (JMP Explore Outliers, Quantile Range).")
        intro.setWordWrap(True)
        intro.setObjectName("dim")
        lay.addWidget(intro)
        form = QHBoxLayout()
        self.tail = QDoubleSpinBox()
        self.tail.setRange(0.01, 0.49)
        self.tail.setSingleStep(0.01)
        self.tail.setDecimals(2)
        self.tail.setValue(model.core.tail_quantile)
        self.q = QDoubleSpinBox()
        self.q.setRange(0.5, 20)
        self.q.setSingleStep(0.5)
        self.q.setValue(model.core.q_value)
        form.addWidget(QLabel("Tail quantile"))
        form.addWidget(self.tail)
        form.addSpacing(16)
        form.addWidget(QLabel("Q"))
        form.addWidget(self.q)
        form.addStretch(1)
        lay.addLayout(form)
        self.count = QLabel()
        self.count.setStyleSheet("font-weight:600;")
        lay.addWidget(self.count)
        self.preview_model = DataFrameModel(colors=colors)
        self.preview = table_view(self.preview_model)
        lay.addWidget(self.preview)
        buttons = QDialogButtonBox()
        self.exclude_button = buttons.addButton("Exclude these rows", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton(QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self.tail.valueChanged.connect(self.update_preview)
        self.q.valueChanged.connect(self.update_preview)
        self.update_preview()

    def update_preview(self):
        df = self.model.preview_outliers(self.tail.value(), self.q.value())
        rows = df["Row"].nunique() if len(df) else 0
        self.count.setText(f"{rows} row{'s' if rows != 1 else ''} would be excluded" if rows else "No outliers with these settings")
        self.preview_model.set_frame(df.set_index("Row") if len(df) else df)
        self.exclude_button.setEnabled(rows > 0)


class OpenOptionsDialog(QDialog):
    def __init__(self, parent, sheets: List[str]):
        super().__init__(parent)
        self.setWindowTitle("Open data")
        form = QFormLayout(self)
        self.sheet = QComboBox()
        self.sheet.addItems(sheets)
        if sheets:
            form.addRow("Sheet", self.sheet)
        self.first_row = QSpinBox()
        self.first_row.setRange(2, 1000)
        self.first_row.setValue(2)
        form.addRow("First data row", self.first_row)
        hint = QLabel("Row 1 is the header. Raise this when limit rows sit between the header and the data.")
        hint.setObjectName("dim")
        hint.setWordWrap(True)
        form.addRow(hint)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)


# ---------------------------------------------------------------------------
# Main window
# ---------------------------------------------------------------------------

class MainWindow(QMainWindow):
    def __init__(self, colors: Dict[str, str]):
        super().__init__()
        self.colors = colors
        self.model = WorkspaceModel()
        self.report_windows: List[CapabilityReportWindow] = []
        self.report_job: Optional[ReportJob] = None
        self.report_thread: Optional[QThread] = None
        self.report_progress: Optional[QProgressDialog] = None
        self.plot_windows: List[QMainWindow] = []
        self.presets = PresetStore()
        self.drive_dialog = None
        self.setWindowTitle("Optical Metrology Tools")
        self.resize(1400, 860)
        self.setAcceptDrops(True)
        self._build_toolbar()
        self._build_body()
        self.refresh()

    # -- layout ---------------------------------------------------------------
    def _build_toolbar(self):
        tb = QToolBar("Main")
        tb.setMovable(False)
        tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.addToolBar(tb)
        c = QColor(self.colors["text"])
        self.act_open = QAction(icons.icon("folder-open", c), "Open", self)
        self.act_open.triggered.connect(self.open_dialog)
        open_menu = QMenu(self)
        open_menu.addAction(icons.icon("folder-open", c), "Open file…", self.open_dialog)
        open_menu.addAction(icons.icon("cloud-download", c), "Download from Google Drive…", self.drive_dialog_open)
        self.act_open.setMenu(open_menu)
        tb.addAction(self.act_open)
        tb.widgetForAction(self.act_open).setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        self.act_specs = QAction(icons.icon("ruler", c), "Specs", self)
        specs_menu = QMenu(self)
        specs_menu.addAction("Edit spec limits table", lambda: self.tabs.setCurrentWidget(self.spec_tab))
        specs_menu.addAction("Import spec limits file…", self.load_limits_dialog)
        specs_menu.addAction("Save spec limits file…", self.save_limits_dialog)
        self.act_specs.setMenu(specs_menu)
        tb.addAction(self.act_specs)
        tb.widgetForAction(self.act_specs).setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.act_clean = QAction(icons.icon("filter", c), "Clean", self)
        clean_menu = QMenu(self)
        self.act_dupes = clean_menu.addAction("Remove duplicates (AAB rule)", self.remove_duplicates_action)
        clean_menu.addAction("Exclude outliers…", self.outliers_dialog)
        self.act_clean.setMenu(clean_menu)
        tb.addAction(self.act_clean)
        tb.widgetForAction(self.act_clean).setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.act_vars = QAction(icons.icon("list-checks", c), "Variables", self)
        self.act_vars.triggered.connect(self.variables_dialog)
        self.presets_menu = QMenu(self)
        self.presets_menu.aboutToShow.connect(self._fill_presets_menu)
        self.act_vars.setMenu(self.presets_menu)
        tb.addAction(self.act_vars)
        tb.widgetForAction(self.act_vars).setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        tb.addSeparator()
        self.act_pc = tb.addAction(icons.icon("play", QColor("#ffffff")), "Process Capability",
                                   lambda: self.run_capability())
        tb.widgetForAction(self.act_pc).setObjectName("primary")
        self.act_box = tb.addAction(icons.icon("chart-candlestick", c), "Box Plot", self.open_box_plot)
        self.act_corr = tb.addAction(icons.icon("chart-scatter", c), "Correlation", self.open_correlation)
        tb.addSeparator()
        self.act_export = tb.addAction(icons.icon("file-down", c), "Export data", self.export_dialog)
        self.act_jmp = QAction(icons.icon("file-code", c), "JMP", self)
        self.act_jmp.setToolTip("Open the data in JMP and make JMP scripts")
        self.jmp_menu = QMenu(self)
        self.act_open_in_jmp = self.jmp_menu.addAction(icons.icon("external-link", c), "Open this data in JMP",
                                                       self.open_data_in_jmp)
        self.jmp_menu.addSeparator()
        tools = self.jmp_menu.addMenu("JMP tool scripts")
        for t in jsl_scripts.TOOL_SCRIPTS:
            a = tools.addAction(t.label, lambda key=t.key: self.open_tool_script(key))
            a.setToolTip(t.description)
        tools.setToolTipsVisible(True)
        self.jmp_menu.addSeparator()
        self.act_spec_script = self.jmp_menu.addAction("Spec limits script from the table…", self.spec_script_dialog)
        self.jmp_menu.addAction("Best Fit report script from JMP code…", self.best_fit_script_dialog)
        self.act_jmp.setMenu(self.jmp_menu)
        tb.addAction(self.act_jmp)
        tb.widgetForAction(self.act_jmp).setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)

    def _build_body(self):
        split = QSplitter(Qt.Orientation.Horizontal)
        self.steps = StepsPanel(self.colors)
        split.addWidget(self.steps)
        self.tabs = QTabWidget()
        self.data_model = DataFrameModel(colors=self.colors)
        self.data_view = table_view(self.data_model)
        self.data_view.clicked.connect(lambda idx: self.select_column(self.data_model.df.columns[idx.column()]))
        self.data_view.horizontalHeader().sectionClicked.connect(
            lambda col: self.select_column(self.data_model.df.columns[col]))
        self.empty = QLabel("Open a CSV or Excel file, or drop it on this window.")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setObjectName("dim")
        data_tab = QWidget()
        dl = QVBoxLayout(data_tab)
        dl.setContentsMargins(0, 0, 0, 0)
        dl.addWidget(self.empty)
        dl.addWidget(self.data_view)
        self.tabs.addTab(data_tab, "Data")
        self.spec_tab = SpecTab(self)
        self.limits_tab = self.spec_tab
        self.tabs.addTab(self.spec_tab, "Spec limits")
        self.excluded_model = DataFrameModel(colors=self.colors)
        self.excluded_tab = table_view(self.excluded_model)
        self.tabs.addTab(self.excluded_tab, "Excluded rows")
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.tabs.addTab(self.log_view, "Log")
        split.addWidget(self.tabs)
        self.panel = ColumnPanel(self)
        split.addWidget(self.panel)
        split.setStretchFactor(1, 1)
        split.setSizes([210, 900, 270])
        self.setCentralWidget(split)

    # -- refresh --------------------------------------------------------------
    def refresh(self, keep_spec_selection: bool = False):
        m = self.model
        loaded = m.data is not None
        self.steps.show_steps(m.steps())
        dim = [c for c in (m.data.columns if loaded else []) if c not in m.variables]
        self.data_model.set_frame(m.data, dim)
        if loaded:
            self.data_view.resizeColumnsToContents()
        self.empty.setVisible(not loaded)
        self.data_view.setVisible(loaded)
        sel = self.spec_tab.view.currentIndex() if keep_spec_selection else None
        self.spec_tab.model.reload()
        self.spec_tab.view.resizeColumnsToContents()
        for c in range(1, 5):  # leave room to type in the limit and distribution columns
            self.spec_tab.view.setColumnWidth(c, max(self.spec_tab.view.columnWidth(c), 90 if c < 4 else 170))
        if sel is not None and sel.isValid() and sel.row() < self.spec_tab.model.rowCount():
            self.spec_tab.view.setCurrentIndex(self.spec_tab.model.index(sel.row(), sel.column()))
        n_spec = m.specs_set() if loaded else 0
        self.tabs.setTabText(1, f"Spec limits ({n_spec}/{len(m.variables)})" if loaded else "Spec limits")
        for w in (self.spec_tab.import_btn, self.spec_tab.save_btn, self.spec_tab.paste_btn,
                  self.spec_tab.clear_btn, self.spec_tab.all_box):
            w.setEnabled(loaded)
        self.excluded_model.set_frame(m.excluded)
        self.excluded_tab.resizeColumnsToContents()
        self.tabs.setTabText(2, f"Excluded rows ({len(m.excluded)})" if len(m.excluded) else "Excluded rows")
        self.log_view.setPlainText("\n".join(m.log))
        for a in (self.act_specs, self.act_clean, self.act_vars, self.act_export, self.act_open_in_jmp):
            a.setEnabled(loaded)
        self.act_spec_script.setEnabled(loaded and not m.limits.empty)
        self.act_dupes.setEnabled(loaded and m.has_duplicate_columns())
        needed = ", ".join((m.core.sn_col_name, m.core.judge_col_name, m.core.date_col_name))
        self.act_dupes.setToolTip("" if loaded and m.has_duplicate_columns() else f"Needs the columns {needed}")
        self.act_pc.setEnabled(loaded and bool(m.variables) and self.report_job is None)
        self.act_box.setEnabled(loaded and bool(m.variables))
        self.act_corr.setEnabled(loaded and len(m.variables) >= 2)
        self.act_box.setToolTip("Box plots of the analysis variables with their spec limits" if loaded and m.variables
                                else "Open a file and choose variables first")
        self.act_corr.setToolTip("Scatter plot of two variables with spec box and fit line" if loaded and len(m.variables) >= 2
                                 else "Needs at least two analysis variables")
        if self.panel.column and keep_spec_selection:
            self.panel.show_column(self.panel.column)
        self.setWindowTitle("Optical Metrology Tools" + (f" — {m.file_name}" if loaded else ""))

    def _message(self, text: str, timeout: int = 6000):
        self.statusBar().showMessage(text, timeout)

    # -- actions (no dialogs; tests call these) --------------------------------
    def open_path(self, path: str, sheet: Optional[str] = None, first_row: int = 2):
        self.model.load(path, sheet, first_row)
        self.refresh()
        self.select_column(self.model.variables[0] if self.model.variables else None)
        self._message(self.model.log[-1])

    def select_column(self, name: Optional[str]):
        self.panel.show_column(name)

    def choose_variables(self, names: List[str]):
        self.model.set_variables(names)
        self.refresh()
        self.panel.show_column(self.panel.column)

    def remove_duplicates(self) -> int:
        n = self.model.remove_duplicates()
        self.refresh()
        self._message(self.model.log[-1])
        return n

    def apply_outliers(self, tail: float, q: float) -> int:
        n = self.model.exclude_outliers(tail, q)
        self.refresh()
        self._message(self.model.log[-1])
        return n

    def load_limits_path(self, path: str) -> int:
        n = self.model.load_limits(path)
        self.refresh()
        self.panel.show_column(self.panel.column)
        self._message(self.model.log[-1])
        return n

    def run_capability(self, background: bool = True) -> Optional[CapabilityReportWindow]:
        """Open the capability report. In the background (the toolbar button) the window
        stays responsive and shows a cancellable progress dialog; the report window opens
        when fitting is done. background=False builds it here and returns the window."""
        if self.report_job is not None:
            return None  # one report at a time
        try:
            build = self.model.report_builder(DEFAULT_GOAL)
        except ValueError as e:
            QMessageBox.warning(self, "Process Capability", str(e))
            return None
        if not background:
            return self._open_report(build())
        n = len(self.model.variables)
        dlg = self._progress_dialog()
        dlg.setRange(0, n)
        dlg.setValue(0)
        dlg.setLabelText("Fitting distributions…")
        # self.report_job / report_thread keep the job and its thread referenced until the thread
        # has stopped (_finish_report_job): dropping the last reference to a running QObject deletes it.
        job, thread = ReportJob(build), QThread()
        job.moveToThread(thread)
        thread.started.connect(job.run)
        job.progressed.connect(self._report_progress)
        job.done.connect(self._report_done)
        job.failed.connect(self._report_failed)
        job.done.connect(thread.quit)
        job.failed.connect(thread.quit)
        self.report_job, self.report_thread, self.report_progress = job, thread, dlg
        self.act_pc.setEnabled(False)
        self._message(f"Fitting distributions for {n} variables…", 0)
        thread.start()
        dlg.show()
        return None

    @Slot()
    def _cancel_report(self):
        if self.report_job is not None:
            self.report_job.cancel()
            if self.report_progress is not None:
                self.report_progress.setLabelText("Cancelling after the current variable…")

    @Slot(int, int, str)
    def _report_progress(self, i: int, n: int, name: str):
        dlg, job = self.report_progress, self.report_job
        if dlg is None or job is None:
            return
        if not job._stop.is_set():
            dlg.setLabelText(f"Fitting {name} ({i + 1} of {n})")
        dlg.setValue(i)  # a modal progress dialog handles pending events here; the job may finish meanwhile

    def _progress_dialog(self) -> QProgressDialog:
        """One progress dialog, reused for every run."""
        dlg = getattr(self, "_progress", None)
        if dlg is None:
            dlg = QProgressDialog("", "Cancel", 0, 1, self)
            dlg.setWindowTitle("Process Capability")
            dlg.setWindowModality(Qt.WindowModality.WindowModal)
            dlg.setMinimumDuration(0)
            dlg.setAutoClose(False)
            dlg.setAutoReset(False)
            dlg.canceled.connect(self._cancel_report)
            self._progress = dlg
        return dlg

    def _finish_report_job(self):
        """The job has emitted its result: stop its thread, wait for it, then let go of both."""
        thread = self.report_thread
        if self.report_progress is not None:
            self.report_progress.hide()
        if thread is not None:
            thread.quit()
            thread.wait()
        self.report_job = self.report_thread = self.report_progress = None
        self.refresh()

    def closeEvent(self, event):
        if self.drive_dialog is not None and self.drive_dialog.background.busy:
            QMessageBox.information(self, "Google Drive", "A download is still running. Close the window when it is done.")
            event.ignore()
            return
        if self.report_job is not None:
            self.report_job.cancel()
        if self.report_thread is not None:
            self.report_thread.quit()
            self.report_thread.wait()
        super().closeEvent(event)

    @Slot(object)
    def _report_done(self, report):
        self._finish_report_job()
        if report is None:
            self._message("Process Capability cancelled")
            return
        self._open_report(report)

    @Slot(str)
    def _report_failed(self, message: str):
        self._finish_report_job()
        QMessageBox.warning(self, "Process Capability", f"The report could not be built: {message}")

    def _open_report(self, report) -> CapabilityReportWindow:
        win = CapabilityReportWindow(report, self.colors, self.model.file_name, self.model.core.file_path)
        if report.fallbacks:
            win.statusBar().showMessage("Not available for this data, Best Fit used instead: "
                                        + ", ".join(f"{k} ({v})" for k, v in report.fallbacks.items()))
        self.report_windows.append(win)
        win.show()
        self._message(f"Process Capability report opened for {len(report.names())} variables")
        return win

    def open_box_plot(self) -> Optional[BoxPlotWindow]:
        m = self.model
        if m.data is None or not m.variables:
            return None
        win = BoxPlotWindow(m.data, m.variables, m.spec, self.colors, m.file_name, m.core.file_path)
        self.plot_windows.append(win)
        win.show()
        self._message(f"Box plot opened for {len(m.variables)} variables")
        return win

    def open_correlation(self) -> Optional[CorrelationWindow]:
        m = self.model
        if m.data is None or len(m.variables) < 2:
            return None
        win = CorrelationWindow(m.data, m.variables, m.spec, self.colors, m.file_name, m.core.file_path)
        self.plot_windows.append(win)
        win.show()
        self._message("Correlation window opened")
        return win

    # -- presets ----------------------------------------------------------------
    def _fill_presets_menu(self):
        menu = self.presets_menu
        menu.clear()
        menu.addAction("Choose variables…", self.variables_dialog)
        menu.addSeparator()
        names = self.presets.names() if self.model.data is not None else []
        if not names:
            a = menu.addAction("No saved presets" if self.model.data is not None else "Open a file first")
            a.setEnabled(False)
        for name in names:
            menu.addAction(icons.icon("bookmark", QColor(self.colors["text"])), name,
                           lambda n=name: self.apply_preset(n))

    def apply_preset(self, name: str) -> List[str]:
        """Use a saved preset as the analysis variables; returns its columns missing from this data."""
        missing = self.model.apply_preset(name, self.presets.get(name))
        self.refresh()
        self.panel.show_column(self.panel.column)
        self._message(self.model.log[-1])
        return missing

    # -- Google Drive -------------------------------------------------------------
    def drive_dialog_open(self):
        from src.qt.drive_dialog import DriveDialog
        self.drive_dialog = DriveDialog(self, self.colors, self.drive_downloaded)
        self.drive_dialog.show()
        return self.drive_dialog

    def drive_downloaded(self, path: str, ask_options: bool = True) -> bool:
        """Open a downloaded file here when it is CSV or Excel; say what to do otherwise."""
        name = os.path.basename(path)
        if not path.lower().endswith(google_drive.DATA_EXTENSIONS):
            hint = (" JMP files cannot be read here: open it in JMP and export it as CSV or Excel."
                    if path.lower().endswith(".jmp") else " Only CSV and Excel files can be opened here.")
            self.model._log(f"Downloaded {name} to {os.path.dirname(path)}.{hint}")
            self.refresh()
            if ask_options:
                QMessageBox.information(self, "Google Drive", f"Saved {path}.{hint}")
            return False
        self.model._log(f"Downloaded {name} from Google Drive to {os.path.dirname(path)}")
        if ask_options:
            self._open_with_options(path)
        else:
            self.open_path(path)
        return True

    # -- JMP ----------------------------------------------------------------------
    def open_data_in_jmp(self) -> Optional[str]:
        path = self.model.core.file_path
        if not path:
            return None
        return self._open_in_jmp(path, f"Opened {os.path.basename(path)}")

    def _open_in_jmp(self, path: str, done: str) -> str:
        used = jsl_scripts.open_in_jmp(path)
        if used:
            self._message(f"{done} in {used}")
        else:
            QMessageBox.information(self, "JMP", jsl_scripts.not_opened_text(path))
        return used

    def open_tool_script(self, key: str) -> str:
        t = jsl_scripts.tool(key)
        return self._open_in_jmp(t.path, f"{t.label}: opened {t.file}")

    def write_spec_script(self, path: str, open_after: bool = True) -> str:
        text, written, skipped = jsl_scripts.spec_setup_script(self.model.limits_rows())
        jsl_scripts.write_script(path, text)
        self.model._log(f"Spec limits script for {written} variables saved to {os.path.basename(path)}")
        self.refresh()
        self._message(f"Spec limits script saved: {path}")
        if open_after and not jsl_scripts.open_in_jmp(path):
            QMessageBox.information(self, "Spec limits script saved", jsl_scripts.not_opened_text(path))
        return path

    def spec_script_dialog(self):
        default = jsl_scripts.default_script_path("spec_setup", self.model.core.file_path)
        path, _ = QFileDialog.getSaveFileName(self, "Save spec limits script", default, "JMP script (*.jsl)")
        if path:
            try:
                self.write_spec_script(path)
            except (OSError, ValueError) as e:
                QMessageBox.warning(self, "Spec limits script", str(e))

    def best_fit_script_dialog(self):
        from src.qt.jmp_dialogs import BestFitScriptDialog
        dlg = BestFitScriptDialog(self, self.colors, self.model.core.file_path)
        dlg.exec()
        if dlg.written:
            self._message(f"Best Fit script saved: {dlg.written}")
        return dlg

    def export_data_path(self, path: str) -> str:
        out = self.model.export_data(path)
        self.refresh()
        return out

    # -- spec limits table actions --------------------------------------------------
    def spec_message(self, text: str, error: bool = False):
        lab = self.spec_tab.message
        lab.setText(text)
        lab.setStyleSheet(f"color:{self.colors['warn']};font-weight:600;" if error else "")
        self._message(text)

    def set_spec_scope(self, all_numeric: bool):
        self.spec_tab.model.all_numeric = bool(all_numeric)
        self.refresh()

    def paste_text(self, text: str) -> str:
        """Apply text copied from Excel; returns the message shown to the user."""
        m = self.model
        lines = [ln for ln in text.replace("\r\n", "\n").replace("\r", "\n").split("\n") if ln.strip()]
        single_column = lines and all("\t" not in ln for ln in lines)
        idx = self.spec_tab.view.currentIndex()
        col = SpecTableModel.COLUMNS[idx.column()] if idx.isValid() else None
        if single_column and col in ("LSL", "Target", "USL"):
            start = self.spec_tab.model.rows[idx.row()]["Variable"]
            applied, errors = m.fill_down(start, col, lines, self.spec_tab.model.names())
            msg = f"Pasted {applied} values into {col}" + (f"; rejected: {'; '.join(errors)}" if errors else "")
        else:
            rows, errors = m.parse_pasted_limits(text)
            applied, unknown, rejected = m.apply_limit_rows(rows)
            msg = f"Pasted limits for {applied} variables"
            if unknown:
                msg += f"; not in the data: {', '.join(unknown)}"
            if errors or rejected:
                msg += f"; rejected: {'; '.join(errors + rejected)}"
        self.refresh(keep_spec_selection=True)
        self.spec_message(msg, error="rejected" in msg or "not in the data" in msg)
        return msg

    def paste_specs(self):
        return self.paste_text(QGuiApplication.clipboard().text())

    def clear_selected_specs(self) -> int:
        n = 0
        for idx in self.spec_tab.view.selectionModel().selectedIndexes():
            col = SpecTableModel.COLUMNS[idx.column()]
            if col in ("LSL", "Target", "USL"):
                self.model.set_spec_field(self.spec_tab.model.rows[idx.row()]["Variable"], col, None)
                n += 1
        self.refresh(keep_spec_selection=True)
        self.spec_message(f"Cleared {n} cells")
        return n

    def clear_all_specs(self):
        if QMessageBox.question(self, "Clear all limits", "Remove the spec limits of every variable?") \
                == QMessageBox.StandardButton.Yes:
            n = self.model.clear_specs()
            self.refresh()
            self.spec_message(f"Cleared the limits of {n} variables")

    def save_limits_path(self, path: str) -> str:
        out = self.model.save_limits(path)
        self.refresh()
        self.spec_message(f"Spec limits saved: {out}")
        return out

    def save_limits_dialog(self):
        base = os.path.splitext(self.model.file_name or "limits")[0]
        default = f"{base}_limits.csv"
        if self.model.core.file_path:
            default = os.path.join(os.path.dirname(self.model.core.file_path), default)
        path, _ = QFileDialog.getSaveFileName(self, "Save spec limits", default, "CSV (*.csv);;Excel (*.xlsx)")
        if path:
            self.save_limits_path(path)

    # -- dialog wrappers ----------------------------------------------------------
    def open_dialog(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open data", "", "Data (*.csv *.xlsx *.xls);;All files (*)")
        if path:
            self._open_with_options(path)

    def _open_with_options(self, path: str):
        sheets = self.model.sheets(path)
        dlg = OpenOptionsDialog(self, sheets)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            self.open_path(path, dlg.sheet.currentText() if sheets else None, dlg.first_row.value())
        except Exception as e:  # file problems are shown, not raised
            QMessageBox.critical(self, "Open data", str(e))

    def load_limits_dialog(self):
        path, _ = QFileDialog.getOpenFileName(self, "Spec limits file", "",
                                              "Limits (*.csv *.xlsx *.xls);;All files (*)")
        if path:
            try:
                self.load_limits_path(path)
            except Exception as e:
                QMessageBox.critical(self, "Spec limits", str(e))

    def remove_duplicates_action(self):
        try:
            n = self.remove_duplicates()
            self._message(f"Removed {n} duplicate rows — see the Excluded rows tab")
        except Exception as e:
            QMessageBox.warning(self, "Remove duplicates", str(e))

    def outliers_dialog(self):
        dlg = OutlierDialog(self, self.model, self.colors)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.apply_outliers(dlg.tail.value(), dlg.q.value())

    def variables_dialog(self):
        if self.model.data is None:
            return
        dlg = VariablesDialog(self, self.model.numeric_columns(), self.model.variables, self.presets)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.choose_variables(dlg.selected())

    def export_dialog(self):
        base = os.path.splitext(self.model.file_name or "data")[0]
        default = f"{base}_processed_{datetime.now():%Y%m%d_%H%M%S}.csv"
        if self.model.core.file_path:
            default = os.path.join(os.path.dirname(self.model.core.file_path), default)
        path, _ = QFileDialog.getSaveFileName(self, "Export processed data", default, "CSV (*.csv);;Excel (*.xlsx)")
        if path:
            self.export_data_path(path)

    # -- drag and drop -------------------------------------------------------------
    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        for url in event.mimeData().urls():
            path = url.toLocalFile()
            if path.lower().endswith((".csv", ".xlsx", ".xls")):
                self._open_with_options(path)
                return
