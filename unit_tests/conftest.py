import os
import shutil
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))


@pytest.fixture(autouse=True)
def _isolated_settings(tmp_path_factory, monkeypatch):
    """Presets go to a temporary folder, never to the user's settings folder."""
    monkeypatch.setenv("OMT_SETTINGS_DIR", str(tmp_path_factory.mktemp("settings")))


@pytest.fixture()
def launched(monkeypatch):
    """Commands that would start JMP or another application, recorded instead of run."""
    from src.io import jmp_bridge
    calls = []
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, *a, **k: calls.append(list(cmd)))
    monkeypatch.setattr(os, "startfile", lambda path: calls.append(["startfile", path]), raising=False)
    monkeypatch.setattr(jmp_bridge, "windows_app_for", lambda extension: "editor.exe")
    return calls


@pytest.fixture()
def tracked():
    """Function listing the files git tracks; the test is skipped in a copy without git (a downloaded zip)."""
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if not shutil.which("git") or not os.path.exists(os.path.join(root, ".git")):
        pytest.skip("needs git and a cloned repository")

    def files(*patterns):
        out = subprocess.run(["git", "ls-files", *patterns], cwd=root, capture_output=True, text=True)
        assert out.stdout.split(), out.stderr
        return out.stdout.split()
    return files
