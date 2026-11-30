"""Download a shared Google Drive file and open it in the main window.

The link field starts empty: the user pastes their own share link.
"""

from __future__ import annotations

from typing import Callable, Dict, Optional

from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout,
)

from src.io import google_drive
from src.qt.background import Background


class DriveDialog(QDialog):
    """Paste a link, pick a folder, download. on_downloaded(path) gets the saved file."""

    def __init__(self, parent, colors: Dict[str, str], on_downloaded: Callable[[str], None],
                 fetch: Optional[Callable] = None, folder: Optional[str] = None):
        super().__init__(parent)
        self.colors = colors
        self.on_downloaded = on_downloaded
        self.fetch = fetch
        self.background = Background(self)
        self.path: Optional[str] = None
        self.setWindowTitle("Download from Google Drive")
        self.resize(620, 260)
        lay = QVBoxLayout(self)
        intro = QLabel("Paste the share link of a CSV or Excel file. The file must be shared as "
                       "'Anyone with the link'. It is saved in the folder below and opened here.")
        intro.setWordWrap(True)
        lay.addWidget(intro)
        form = QFormLayout()
        self.link = QLineEdit()
        self.link.setPlaceholderText("Paste the share link")
        self.link.textChanged.connect(self._check)
        form.addRow("Link", self.link)
        row = QHBoxLayout()
        self.folder = QLineEdit(folder or google_drive.default_folder())
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        row.addWidget(self.folder, 1)
        row.addWidget(browse)
        form.addRow("Save to", row)
        lay.addLayout(form)
        hint = QLabel("Links that work: drive.google.com/file/d/<file id>/view, drive.google.com/open?id=<file id>, "
                      "drive.google.com/uc?id=<file id>")
        hint.setObjectName("dim")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        self.message = QLabel("")
        self.message.setWordWrap(True)
        lay.addWidget(self.message)
        lay.addStretch(1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.download_button = buttons.addButton("Download and open", QDialogButtonBox.ButtonRole.ActionRole)
        self.download_button.clicked.connect(lambda: self.download())
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self._check()

    def _check(self, *_):
        text = self.link.text().strip()
        ok = google_drive.file_id_from_link(text) is not None
        self.download_button.setEnabled(ok and not self.background.busy)
        if text and not ok:
            self._say("This is not a Google Drive file link", error=True)
        elif not self.background.busy:
            self._say("")

    def _say(self, text: str, error: bool = False):
        self.message.setText(text)
        self.message.setStyleSheet(f"color:{self.colors['warn']};font-weight:600;" if error else "")

    def _browse(self):
        path = QFileDialog.getExistingDirectory(self, "Save the download in", self.folder.text())
        if path:
            self.folder.setText(path)

    def download(self, background: bool = True) -> Optional[str]:
        """Download, then hand the file to on_downloaded and close. background=False waits here (tests)."""
        link, folder = self.link.text().strip(), self.folder.text().strip()
        if self.background.busy:
            return None
        if not folder:
            self._say("Choose a folder to save the file in", error=True)
            return None

        def work():
            return google_drive.download(link, folder, self.fetch)

        def done(path):
            self.path = path
            self.download_button.setEnabled(True)
            self._say(f"Saved {path}")
            self.accept()
            self.on_downloaded(path)

        def failed(message):
            self.download_button.setEnabled(True)
            self._say(message, error=True)

        if not background:
            try:
                done(work())
            except Exception as e:  # shown in the dialog, like the background path
                failed(str(e))
            return self.path
        self.download_button.setEnabled(False)
        self._say("Downloading…")
        self.background.start(work, done, failed)
        return None

    def done(self, result):  # QDialog.done: keep the dialog until a running download has finished
        if self.background.busy:
            self._say("Still downloading…")
            return
        super().done(result)
