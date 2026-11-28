"""The three application entry points import cleanly (no window is opened on import)."""

import importlib.util
import os

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


@pytest.mark.parametrize("name", ["main.py", "main_python.py", "main_jmp.py"])
def test_entrypoint_imports(name):
    spec = importlib.util.spec_from_file_location(name[:-3], os.path.join(ROOT, "app", name))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
