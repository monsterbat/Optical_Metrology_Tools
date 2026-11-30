"""Packaging settings point at the PySide6 window, and the old tkinter window is gone."""

import importlib.util
import os
import re
import subprocess

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SPEC = os.path.join(ROOT, "build_tools", "optical_metrology_tools.spec")


def _tracked(*patterns):
    out = subprocess.run(["git", "ls-files", *patterns], cwd=ROOT, capture_output=True, text=True)
    files = out.stdout.split()
    assert files, out.stderr
    return files


def _run_spec():
    """Execute the spec with stand-ins for PyInstaller's classes and return what it asked for."""
    seen = {}

    class Record:
        def __init__(self, *args, **kwargs):
            seen.setdefault(type(self).__name__, []).append((args, kwargs))
            self.pure, self.scripts, self.binaries, self.datas = [], [], [], kwargs.get("datas", [])

    names = {n: type(n, (Record,), {}) for n in ("Analysis", "PYZ", "EXE", "COLLECT", "BUNDLE")}
    code = compile(open(SPEC, encoding="utf-8").read(), SPEC, "exec")
    exec(code, {"SPECPATH": os.path.dirname(SPEC), "__file__": SPEC, **names})
    return seen


def test_only_one_packaging_spec():
    assert sorted(f for f in _tracked("build_tools") if f.endswith(".spec")) == \
        ["build_tools/optical_metrology_tools.spec"]


def test_spec_entry_point_and_files_exist():
    seen = _run_spec()
    (args, kwargs), = seen["Analysis"]
    assert [os.path.relpath(p, ROOT) for p in args[0]] == [os.path.join("app", "main_qt.py")]
    datas = kwargs["datas"]
    tracked_jsl = {os.path.basename(f) for f in _tracked("scripts/jsl/*.jsl")}
    assert {os.path.basename(src) for src, dest in datas} == tracked_jsl
    assert all(os.path.isfile(src) and dest == "scripts/jsl" for src, dest in datas)
    for module in kwargs["hiddenimports"]:
        assert importlib.util.find_spec(module) is not None, module
    assert "tkinter" in kwargs["excludes"]
    assert seen["BUNDLE"][0][1]["name"] == "Optical Metrology Tools.app"


def test_no_tkinter_left():
    tk_backend = "backend_" + "tkagg"  # split so this file does not match itself
    pattern = re.compile(r"^\s*(?:import|from)\s+tkinter\b|" + tk_backend, re.M | re.I)
    hits = [f for f in _tracked("*.py") if pattern.search(open(os.path.join(ROOT, f), encoding="utf-8").read())]
    assert hits == []


def test_requirements_have_no_seaborn():
    for name in ("requirements.txt", "requirements-dev.txt"):
        text = open(os.path.join(ROOT, name), encoding="utf-8").read().lower()
        assert "seaborn" not in text and "tkinter" not in text
