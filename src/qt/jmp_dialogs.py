"""JMP dialogs: Compare with JMP (report window) and the Best Fit script from JMP code.

The work itself is in src/io/jmp_bridge.py and src/io/jsl_scripts.py; these
classes only collect input and show results. Methods without a file dialog
(run_in_jmp, save_package, load_results, generate) are what the tests call.
"""

from __future__ import annotations

import os
import tempfile
from typing import Callable, Dict, Optional, Sequence

import pandas as pd
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QMessageBox,
    QPlainTextEdit, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from src.io import jmp_bridge, jsl_scripts
from src.qt import icons
from src.qt.background import Background
from src.qt.report_model import ReportModel


class CompareWithJmpDialog(QDialog):
    """Run the report's analysis in JMP (here, or on a computer that has JMP) and compare value by value."""

    COLUMNS = ("Variable", "Metric", "Ours", "JMP", "Difference", "Match")

    def __init__(self, parent, report: ReportModel, colors: Dict[str, str],
                 find_jmp: Optional[Callable[[], Optional[str]]] = None, run: Optional[Callable] = None):
        super().__init__(parent)
        self.report = report
        self.colors = colors
        self.jmp_path = (find_jmp or jmp_bridge.find_jmp)()
        self._run = run or jmp_bridge.run_capability_in_jmp
        self.table: Optional[pd.DataFrame] = None
        self.background = Background(self)
        self.setWindowTitle("Compare with JMP")
        self.resize(860, 560)
        lay = QVBoxLayout(self)
        status = (f"JMP found: {self.jmp_path}" if self.jmp_path else
                  "JMP is not installed on this computer. Save the script, run it on a computer with JMP, "
                  "then load the two CSV files it writes.")
        self.status = QLabel(status)
        self.status.setWordWrap(True)
        lay.addWidget(self.status)
        note = QLabel("JMP gets the same rows and, for each variable, the distribution selected in this report, "
                      "so the two results can be compared value by value.")
        note.setObjectName("dim")
        note.setWordWrap(True)
        lay.addWidget(note)
        row = QHBoxLayout()
        c = QColor(colors["text"])
        self.run_button = QPushButton(icons.icon("external-link", c), "Run in JMP now")
        self.run_button.clicked.connect(lambda: self.run_in_jmp())
        self.run_button.setEnabled(bool(self.jmp_path))
        self.save_button = QPushButton(icons.icon("file-down", c), "Save script for JMP…")
        self.save_button.clicked.connect(self.save_package_dialog)
        self.load_button = QPushButton(icons.icon("upload", c), "Load JMP results…")
        self.load_button.clicked.connect(self.load_results_dialog)
        for b in (self.run_button, self.save_button, self.load_button):
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        self.headline = QLabel("")
        f = QFont()
        f.setBold(True)
        self.headline.setFont(f)
        lay.addWidget(self.headline)
        self.source = QLabel("")
        self.source.setObjectName("dim")
        self.source.setWordWrap(True)
        lay.addWidget(self.source)
        self.grid = QTableWidget(0, len(self.COLUMNS))
        self.grid.setHorizontalHeaderLabels(self.COLUMNS)
        self.grid.verticalHeader().setVisible(False)
        self.grid.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.grid.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        lay.addWidget(self.grid, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self.export_button = buttons.addButton("Export to CSV…", QDialogButtonBox.ButtonRole.ActionRole)
        self.export_button.setEnabled(False)
        self.export_button.clicked.connect(self.export_dialog)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

    # -- actions ------------------------------------------------------------
    def run_in_jmp(self, background: bool = True, folder: Optional[str] = None) -> Optional[pd.DataFrame]:
        """Start JMP with the generated script and compare when it has written its tables.

        background=False waits here and returns the comparison (tests)."""
        if not self.jmp_path or self.background.busy:
            return None
        folder = folder or tempfile.mkdtemp(prefix="omt_jmp_")
        data, specs, path = self.report.data, self.report.jmp_variables(), self.jmp_path

        def work():
            return self._run(data, specs, folder, path)

        def done(tables):
            self._set_busy(False)
            self.show_comparison(list(tables.values()), source=folder)

        def failed(message):
            self._set_busy(False)
            self.headline.setText("JMP run failed")
            self.source.setText(f"{message}\nFiles: {folder}")

        if not background:
            try:
                done(work())
            except Exception as e:  # same message as in the background path
                failed(str(e))
            return self.table
        self._set_busy(True)
        self.background.start(work, done, failed)
        return None

    def _set_busy(self, busy: bool):
        self.run_button.setEnabled(not busy and bool(self.jmp_path))
        self.load_button.setEnabled(not busy)
        if busy:
            self.headline.setText("JMP is running the analysis…")
            self.source.setText("JMP opens in the background and quits when it has written its tables.")

    def save_package(self, folder: str) -> Dict[str, str]:
        files = jmp_bridge.write_jmp_package(self.report.data, self.report.jmp_variables(), folder)
        self.headline.setText("Script saved for JMP")
        self.source.setText(f"Run {files['script']} in JMP. It writes {jmp_bridge.OVERALL_CSV} and "
                            f"{jmp_bridge.WITHIN_CSV} into the same folder; then click Load JMP results.")
        return files

    def load_results(self, paths: Sequence[str]) -> pd.DataFrame:
        tables = [jmp_bridge.read_jmp_summary(p) for p in paths]
        return self.show_comparison(tables, source=", ".join(paths))

    def show_comparison(self, tables: Sequence[pd.DataFrame], source: str = "") -> pd.DataFrame:
        table = self.report.compare_with_jmp(tables)
        self.table = table
        matched = int(table["Match"].sum()) if len(table) else 0
        tol = jmp_bridge.DEFAULT_TOLERANCE
        if len(table):
            self.headline.setText(f"{matched} of {len(table)} values match "
                                  f"(indices ±{tol['index']}, percent ±{tol['percent']})")
        else:
            self.headline.setText("No variable of this report was found in the JMP results")
        self.source.setText(f"JMP results: {source}" if source else "")
        self.grid.setRowCount(len(table))
        warn = QColor(self.colors["warn"])
        for i, r in enumerate(table.itertuples(index=False)):
            cells = (r.Variable, r.Metric, f"{r.Ours:.6f}", f"{r.JMP:.6f}", f"{r.Difference:+.6f}",
                     "yes" if r.Match else "NO")
            for j, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if j >= 2:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if not r.Match:
                    item.setForeground(warn)
                self.grid.setItem(i, j, item)
        self.export_button.setEnabled(bool(len(table)))
        return table

    def export_csv(self, path: str) -> str:
        if self.table is None:
            raise ValueError("Nothing to export yet")
        self.table.to_csv(path, index=False, encoding="utf-8-sig")
        return path

    # -- dialog wrappers ----------------------------------------------------
    def save_package_dialog(self):
        folder = QFileDialog.getExistingDirectory(self, "Folder for the JMP script and data")
        if folder:
            try:
                self.save_package(folder)
            except Exception as e:
                QMessageBox.warning(self, "Compare with JMP", f"Could not save: {e}")

    def load_results_dialog(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "JMP summary CSV files", "", "CSV (*.csv);;All files (*)")
        if paths:
            try:
                self.load_results(paths)
            except Exception as e:
                QMessageBox.warning(self, "Compare with JMP", f"Could not read the JMP results: {e}")

    def export_dialog(self):
        path, _ = QFileDialog.getSaveFileName(self, "Export comparison", "ours_vs_jmp.csv", "CSV (*.csv)")
        if path:
            self.export_csv(path)

    def done(self, result):  # QDialog.done: wait for a running JMP job before the dialog goes away
        if self.background.busy:
            QMessageBox.information(self, "Compare with JMP", "JMP is still running. Close JMP to stop it.")
            return
        super().done(result)


class BestFitScriptDialog(QDialog):
    """Paste the script JMP saved for a Process Capability report; get the Best Fit report script."""

    def __init__(self, parent, colors: Dict[str, str], data_path: Optional[str] = None,
                 open_file: Callable[[str], str] = jsl_scripts.open_in_jmp):
        super().__init__(parent)
        self.data_path = data_path
        self.open_file = open_file
        self.written: Optional[str] = None
        self.setWindowTitle("Best Fit report script from JMP code")
        self.resize(720, 520)
        lay = QVBoxLayout(self)
        c = QColor(colors["text"])
        step1 = QLabel("1. In JMP, open the data and the Process Capability launch window, pick the columns and "
                       "their distributions, run it, then use Save Script > To Clipboard on the report.")
        step1.setWordWrap(True)
        lay.addWidget(step1)
        self.launch_button = QPushButton(icons.icon("external-link", c), "Open the launch window in JMP")
        self.launch_button.clicked.connect(lambda: self._open(jsl_scripts.tool("launch").path))
        row = QHBoxLayout()
        row.addWidget(self.launch_button)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addWidget(QLabel("2. Paste the script here:"))
        self.code = QPlainTextEdit()
        self.code.setPlaceholderText("Process Capability( Process Variables( ... ), ... )")
        lay.addWidget(self.code, 1)
        self.message = QLabel("")
        self.message.setWordWrap(True)
        lay.addWidget(self.message)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.generate_button = buttons.addButton("Save Best Fit script…", QDialogButtonBox.ButtonRole.AcceptRole)
        self.generate_button.clicked.connect(self.generate_dialog)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self._warn = colors["warn"]

    def _open(self, path: str):
        if not self.open_file(path):
            QMessageBox.information(self, "JMP", jsl_scripts.not_opened_text(path))

    def generate(self, path: str, open_after: bool = True) -> str:
        """Write the report script to path (and open it in JMP). Raises ValueError for unusable code."""
        variables = jsl_scripts.extract_process_variables(self.code.toPlainText())
        jsl_scripts.write_script(path, jsl_scripts.best_fit_report_script(variables))
        self.written = path
        if open_after:
            self._open(path)
        return path

    def generate_dialog(self):
        try:
            jsl_scripts.extract_process_variables(self.code.toPlainText())
        except ValueError as e:
            self.message.setText(str(e))
            self.message.setStyleSheet(f"color:{self._warn};font-weight:600;")
            return
        default = jsl_scripts.default_script_path("jmp_pc_report_generate_best_fit", self.data_path)
        path, _ = QFileDialog.getSaveFileName(self, "Save Best Fit script", default, "JMP script (*.jsl)")
        if not path:
            return
        self.generate(path)
        self.accept()


def save_report_script(report: ReportModel, path: str) -> str:
    """Best Fit report script with the distributions selected in a report window."""
    text = jsl_scripts.best_fit_report_script(jsl_scripts.process_variables_text(report.jmp_distributions()))
    return jsl_scripts.write_script(path, text)
