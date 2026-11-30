"""Download a shared Google Drive file so it can be opened like a local file.

The user pastes the share link; nothing is stored or filled in ahead of time.
The file has to be shared as "Anyone with the link". gdown does the download
(no account or key needed); it is imported only when a download starts.
"""

from __future__ import annotations

import os
import re
import shutil
import tempfile
from typing import Callable, Optional

# /file/d/<id>/..., open?id=<id>, uc?id=<id>&export=download, .../d/<id>/edit
_PATTERNS = (
    re.compile(r"/file/d/([A-Za-z0-9_-]{10,})"),
    re.compile(r"[?&]id=([A-Za-z0-9_-]{10,})"),
    re.compile(r"/d/([A-Za-z0-9_-]{10,})(?:[/?#]|$)"),
)
_BARE_ID = re.compile(r"^[A-Za-z0-9_-]{20,}$")

DATA_EXTENSIONS = (".csv", ".xlsx", ".xls")


def file_id_from_link(link: str) -> Optional[str]:
    """Google Drive file id from a share link (or a bare id); None when there is none."""
    text = (link or "").strip()
    if not text:
        return None
    if _BARE_ID.match(text):
        return text
    if "google." not in text:
        return None
    for pattern in _PATTERNS:
        m = pattern.search(text)
        if m:
            return m.group(1)
    return None


def _gdown_fetch(file_id: str, folder: str) -> Optional[str]:
    import gdown  # optional dependency, only needed here
    return gdown.download(id=file_id, output=folder.rstrip(os.sep) + os.sep, quiet=True)


def _free_name(folder: str, name: str) -> str:
    """name, or 'name (1)', 'name (2)' ... so an existing file is never overwritten."""
    stem, ext = os.path.splitext(name)
    candidate, n = name, 1
    while os.path.exists(os.path.join(folder, candidate)):
        candidate = f"{stem} ({n}){ext}"
        n += 1
    return os.path.join(folder, candidate)


def download(link: str, folder: str, fetch: Optional[Callable[[str, str], Optional[str]]] = None) -> str:
    """Download the linked file into folder and return its path.

    The server's file name is kept; a file of the same name already in folder is
    left alone and the download gets a numbered name instead."""
    file_id = file_id_from_link(link)
    if not file_id:
        raise ValueError("This is not a Google Drive file link. Copy the link from Share > Copy link.")
    os.makedirs(folder, exist_ok=True)
    work = tempfile.mkdtemp(prefix="omt_drive_")
    try:
        try:
            got = (fetch or _gdown_fetch)(file_id, work)
        except Exception as e:  # network, permission, quota: one readable message
            raise RuntimeError(f"Download failed: {e}. Check that the file is shared as "
                               "'Anyone with the link'.") from e
        if not got or not os.path.isfile(got):
            raise RuntimeError("Download failed: nothing was received. Check that the file is shared as "
                               "'Anyone with the link'.")
        target = _free_name(folder, os.path.basename(got))
        shutil.move(got, target)
        return target
    finally:
        shutil.rmtree(work, ignore_errors=True)


def default_folder() -> str:
    downloads = os.path.join(os.path.expanduser("~"), "Downloads")
    return downloads if os.path.isdir(downloads) else os.path.expanduser("~")
