"""Google Drive download and variable presets in the PySide6 main window.

The download is faked (no network); presets go to a temporary settings folder
(conftest sets OMT_SETTINGS_DIR).
"""

import json
import os
import re
import subprocess

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import pytest  # noqa: E402

pytest.importorskip("PySide6")

import shiboken6  # noqa: E402

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from src.io import google_drive as gd  # noqa: E402
from src.io import presets as ps  # noqa: E402
from src.qt.drive_dialog import DriveDialog  # noqa: E402
from src.qt.main_window import MainWindow, VariablesDialog  # noqa: E402
from src.qt.theme import apply_theme  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
FAKE_ID = "1AbCdEfGhIjKlMnOpQrStUvWxYz012345"  # made up, 33 characters like a real id


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture()
def colors(qapp):
    return apply_theme(qapp, dark=False)


@pytest.fixture()
def track(qapp):
    """Top-level dialogs made in a test, deleted at its end (left for interpreter exit, Qt warns)."""
    made = []
    yield made.append
    for w in made:
        w.close()
        shiboken6.delete(w)


def sample_frame(n=60):
    rng = np.random.default_rng(3)
    return pd.DataFrame({"Alpha": rng.normal(5, 1, n), "Beta": rng.normal(2, 0.1, n),
                         "Gamma": rng.gamma(2, 1, n), "Note": ["x"] * n})


def fake_fetch(content: pd.DataFrame, name="measurements.csv", calls=None):
    def fetch(file_id, folder):
        if calls is not None:
            calls.append((file_id, folder))
        path = os.path.join(folder, name)
        if name.endswith(".csv"):
            content.to_csv(path, index=False)
        else:
            open(path, "wb").write(b"not really a file")
        return path
    return fetch


# ---------------------------------------------------------------------------
# Google Drive
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("link", [
    f"https://drive.google.com/file/d/{FAKE_ID}/view?usp=sharing",
    f"https://drive.google.com/file/d/{FAKE_ID}/view?usp=drive_link",
    f"https://drive.google.com/open?id={FAKE_ID}",
    f"https://drive.google.com/uc?id={FAKE_ID}&export=download",
    f"https://docs.google.com/spreadsheets/d/{FAKE_ID}/edit#gid=0",
    f"  {FAKE_ID}  ",
])
def test_file_id_from_links(link):
    assert gd.file_id_from_link(link) == FAKE_ID


@pytest.mark.parametrize("link", ["", "   ", "https://example.com/file/d/abcdefghijklmnop/view", "hello"])
def test_not_a_drive_link(link):
    assert gd.file_id_from_link(link) is None


def test_download_keeps_existing_files(tmp_path):
    calls = []
    (tmp_path / "measurements.csv").write_text("mine")
    out = gd.download(f"https://drive.google.com/open?id={FAKE_ID}", str(tmp_path), fake_fetch(sample_frame(), calls=calls))
    assert calls[0][0] == FAKE_ID and calls[0][1] != str(tmp_path)  # fetched into a scratch folder first
    assert os.path.basename(out) == "measurements (1).csv"
    assert (tmp_path / "measurements.csv").read_text() == "mine"
    assert len(pd.read_csv(out)) == 60
    assert not os.path.exists(calls[0][1])  # scratch folder removed


def test_download_errors_are_readable(tmp_path):
    with pytest.raises(ValueError, match="not a Google Drive"):
        gd.download("https://example.com/x", str(tmp_path), fake_fetch(sample_frame()))

    def refused(file_id, folder):
        raise OSError("Cannot retrieve the public link of the file")
    with pytest.raises(RuntimeError, match="Anyone with the link"):
        gd.download(FAKE_ID, str(tmp_path), refused)
    with pytest.raises(RuntimeError, match="nothing was received"):
        gd.download(FAKE_ID, str(tmp_path), lambda i, f: None)


def test_dialog_starts_empty_without_any_link(qapp, colors, track, tmp_path):
    dlg = DriveDialog(None, colors, lambda p: None, folder=str(tmp_path))
    track(dlg)
    assert dlg.link.text() == ""
    assert "http" not in dlg.link.placeholderText() and "google" not in dlg.link.placeholderText().lower()
    assert not dlg.download_button.isEnabled()
    dlg.link.setText("https://example.com/abc")
    assert not dlg.download_button.isEnabled() and "not a Google Drive" in dlg.message.text()
    dlg.link.setText(f"https://drive.google.com/file/d/{FAKE_ID}/view")
    assert dlg.download_button.isEnabled() and dlg.message.text() == ""


def test_no_drive_link_in_the_program():
    """No real Drive link is written into the program (only made-up ids in the tests)."""
    files = subprocess.run(["git", "ls-files", "*.py", "*.jsl", "*.md", "*.spec"], cwd=ROOT,
                           capture_output=True, text=True).stdout.split()
    pattern = re.compile(r"(?:drive|docs)\.google\.com/\S*(?:/d/|id=)([A-Za-z0-9_-]{20,})")
    found = []
    for f in files:
        text = open(os.path.join(ROOT, f), encoding="utf-8", errors="ignore").read()
        found += [(f, m) for m in pattern.findall(text) if m != FAKE_ID]
    assert not found


def test_download_opens_the_file_in_the_main_window(qapp, colors, track, tmp_path):
    w = MainWindow(colors)
    dlg = DriveDialog(w, colors, lambda p: w.drive_downloaded(p, ask_options=False),
                      fetch=fake_fetch(sample_frame()), folder=str(tmp_path / "dl"))
    dlg.link.setText(f"https://drive.google.com/file/d/{FAKE_ID}/view?usp=sharing")
    path = dlg.download(background=False)
    assert path == str(tmp_path / "dl" / "measurements.csv") and os.path.isfile(path)
    assert w.model.file_name == "measurements.csv" and len(w.model.data) == 60
    assert any("Google Drive" in line for line in w.model.log)
    w.close()


def test_download_in_the_background(qapp, colors, track, tmp_path):
    got = []
    dlg = DriveDialog(None, colors, got.append, fetch=fake_fetch(sample_frame()), folder=str(tmp_path))
    track(dlg)
    dlg.link.setText(FAKE_ID)
    dlg.download()
    assert dlg.background.wait(30)
    assert got == [str(tmp_path / "measurements.csv")]


def test_failed_download_stays_in_the_dialog(qapp, colors, track, tmp_path):
    got = []

    def refused(file_id, folder):
        raise OSError("403 Forbidden")
    dlg = DriveDialog(None, colors, got.append, fetch=refused, folder=str(tmp_path))
    track(dlg)
    dlg.link.setText(FAKE_ID)
    assert dlg.download(background=False) is None
    assert not got and "Anyone with the link" in dlg.message.text() and dlg.download_button.isEnabled()


def test_downloaded_jmp_file_is_not_opened(qapp, colors, track, tmp_path):
    w = MainWindow(colors)
    path = tmp_path / "table.jmp"
    path.write_bytes(b"x")
    assert w.drive_downloaded(str(path), ask_options=False) is False
    assert w.model.data is None and "export it as CSV or Excel" in w.model.log[-1]
    w.close()


def test_open_button_offers_google_drive(qapp, colors, track):
    w = MainWindow(colors)
    assert [a.text() for a in w.act_open.menu().actions()] == ["Open file…", "Download from Google Drive…"]
    dlg = w.drive_dialog_open()
    assert isinstance(dlg, DriveDialog) and dlg.link.text() == ""
    dlg.reject()
    w.close()


# ---------------------------------------------------------------------------
# Presets
# ---------------------------------------------------------------------------

def test_settings_folder_is_outside_the_program(monkeypatch):
    monkeypatch.delenv("OMT_SETTINGS_DIR", raising=False)
    folder = os.path.abspath(ps.settings_dir())
    assert not folder.startswith(ROOT) and folder.endswith(ps.APP_FOLDER)


def test_store_save_reload_delete(tmp_path):
    store = ps.PresetStore(str(tmp_path))
    assert store.names() == [] and store.problem == ""
    store.save("Optics", ["Alpha", "Gamma"])
    store.save(" Mech ", ["Beta"])
    again = ps.PresetStore(str(tmp_path))
    assert again.names() == ["Optics", "Mech"] and again.get("Optics") == ["Alpha", "Gamma"]
    raw = json.load(open(tmp_path / ps.FILE_NAME, encoding="utf-8"))
    assert raw["Optics"] == ["Alpha", "Gamma"] and "_comment" in raw
    assert again.delete(["Optics", "nope"]) == 1
    assert ps.PresetStore(str(tmp_path)).names() == ["Mech"]
    with pytest.raises(ValueError):
        store.save("", ["Alpha"])
    with pytest.raises(ValueError):
        store.save("Empty", [])


def test_old_preset_file_format_is_read(tmp_path):
    (tmp_path / ps.FILE_NAME).write_text(json.dumps({"Example": ["Variable_A"], "Custom": [],
                                                     "_comment": "old file"}), encoding="utf-8")
    store = ps.PresetStore(str(tmp_path))
    assert store.names() == ["Example", "Custom"]


def test_unreadable_file_is_kept(tmp_path):
    (tmp_path / ps.FILE_NAME).write_text("{ broken", encoding="utf-8")
    store = ps.PresetStore(str(tmp_path))
    assert store.names() == [] and "could not be read" in store.problem
    store.save("New", ["Alpha"])
    assert (tmp_path / (ps.FILE_NAME + ".unreadable")).read_text(encoding="utf-8") == "{ broken"
    assert ps.PresetStore(str(tmp_path)).names() == ["New"]


def test_import_variable_list(tmp_path):
    store = ps.PresetStore(str(tmp_path / "s"))
    csv = tmp_path / "line_a.csv"
    pd.DataFrame({"Variable": ["Alpha", "Gamma", "Alpha", "Missing"], "LSL": [1, 2, 3, 4]}).to_csv(csv, index=False)
    name, cols = store.import_file(str(csv))
    assert name == "line_a" and cols == ["Alpha", "Gamma", "Missing"]  # header and repeats dropped
    xlsx = tmp_path / "line_b.xlsx"
    pd.DataFrame({0: ["Beta", "Gamma"]}).to_excel(xlsx, header=False, index=False)
    assert store.import_file(str(xlsx)) == ("line_b", ["Beta", "Gamma"])
    with pytest.raises(ValueError):
        store.import_file(str(tmp_path / "list.txt"))


def loaded_window(colors, tmp_path):
    path = tmp_path / "data.csv"
    sample_frame().to_csv(path, index=False)
    w = MainWindow(colors)
    w.open_path(str(path))
    return w


def test_variables_dialog_presets(qapp, colors, track, tmp_path):
    w = loaded_window(colors, tmp_path)
    store = w.presets
    store.save("Two", ["Alpha", "Gamma", "Other"])
    dlg = VariablesDialog(w, w.model.numeric_columns(), w.model.variables, store)
    assert [dlg.preset_box.itemText(i) for i in range(dlg.preset_box.count())] == [VariablesDialog.NO_PRESET, "Two"]
    missing = dlg.apply_preset("Two")
    assert missing == ["Other"] and dlg.selected() == ["Alpha", "Gamma"]
    assert "2 of 3 columns found" in dlg.preset_note.text() and "Other" in dlg.preset_note.text()
    dlg.list.item(1).setCheckState(Qt.CheckState.Checked)  # Beta
    dlg.save_preset("All three")
    assert store.get("All three") == ["Alpha", "Beta", "Gamma"]
    assert dlg.preset_box.currentText() == "All three"
    lst = tmp_path / "from_file.csv"
    pd.DataFrame({"Variable": ["Beta"]}).to_csv(lst, index=False)
    assert dlg.import_preset(str(lst)) == "from_file" and dlg.selected() == ["Beta"]
    assert dlg.delete_presets(["Two", "from_file"]) == 2
    assert ps.PresetStore().names() == ["All three"]
    w.close()


def test_choosing_a_preset_in_the_box_ticks_it(qapp, colors, track, tmp_path):
    w = loaded_window(colors, tmp_path)
    w.presets.save("Only beta", ["Beta"])
    dlg = VariablesDialog(w, w.model.numeric_columns(), w.model.variables, w.presets)
    dlg.preset_box.setCurrentIndex(dlg.preset_box.findData("Only beta"))
    assert dlg.selected() == ["Beta"]
    w.close()


def test_main_window_applies_a_preset(qapp, colors, track, tmp_path):
    w = loaded_window(colors, tmp_path)
    assert w.model.variables == ["Alpha", "Beta", "Gamma"]
    w.presets.save("Pair", ["Gamma", "Alpha", "Nope"])
    w._fill_presets_menu()
    assert "Pair" in [a.text() for a in w.presets_menu.actions()]
    assert w.apply_preset("Pair") == ["Nope"]
    assert w.model.variables == ["Alpha", "Gamma"]
    assert "not in this data: Nope" in w.model.log[-1]
    assert w.steps.detail_text("Variables") == "2 selected"
    w.close()


def test_presets_menu_before_a_file_is_open(qapp, colors, track):
    w = MainWindow(colors)
    w.presets.save("Pair", ["Alpha"])
    w._fill_presets_menu()
    texts = [a.text() for a in w.presets_menu.actions() if a.text()]
    assert texts == ["Choose variables…", "Open a file first"]
    w.close()


def test_main_window_stays_open_while_downloading(qapp, colors, track, monkeypatch, tmp_path):
    import threading
    from PySide6.QtWidgets import QMessageBox
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    release = threading.Event()
    w = MainWindow(colors)
    track(w)
    w.show()
    dlg = w.drive_dialog_open()

    def slow_fetch(file_id, folder):
        release.wait(30)
        return fake_fetch(sample_frame())(file_id, folder)
    dlg.fetch = slow_fetch
    dlg.on_downloaded = lambda p: w.drive_downloaded(p, ask_options=False)
    dlg.folder.setText(str(tmp_path))
    dlg.link.setText(FAKE_ID)
    dlg.download()
    assert dlg.background.busy
    assert w.close() is False and w.isVisible()
    release.set()
    assert dlg.background.wait(30) and w.model.file_name == "measurements.csv"
    assert w.close() is True
