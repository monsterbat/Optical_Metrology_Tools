import os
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
    calls = []
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, *a, **k: calls.append(list(cmd)))
    return calls
