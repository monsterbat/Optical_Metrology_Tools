"""The made-up sample data in examples/ goes through the whole workflow, with the numbers the README quotes."""

import contextlib
import io
import os
import sys

import pandas as pd
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "examples"))

import make_sample_data  # noqa: E402
from src.qt.workspace_model import WorkspaceModel  # noqa: E402


@pytest.fixture(scope="module")
def walked(tmp_path_factory):
    out = tmp_path_factory.mktemp("sample")
    with contextlib.redirect_stdout(io.StringIO()):
        make_sample_data.main(str(out))
        m = WorkspaceModel()
        m.load(str(out / "sample_measurements.csv"))
        loaded = len(m.data)
        dupes = m.remove_duplicates()
        outliers = m.exclude_outliers(0.10, 3.0)
        specs = m.load_limits(str(out / "sample_spec_limits.csv"))
        report = m.build_report(1.33)
    return out, loaded, dupes, outliers, specs, report


def test_sample_files(walked):
    out, *_ = walked
    data = pd.read_csv(out / "sample_measurements.csv")
    limits = pd.read_csv(out / "sample_spec_limits.csv")
    assert len(data) == 318 and data.iloc[:, 0].str.startswith("DEMO").all()
    assert list(limits["Variable"]) == make_sample_data.VARIABLES


def test_sample_walkthrough_matches_readme(walked):
    _out, loaded, dupes, outliers, specs, report = walked
    assert (loaded, dupes, outliers, specs) == (318, 18, 1, 6)
    assert not report.skipped and list(report.variables) == make_sample_data.VARIABLES
    ppk = {name: v.capability.ppk for name, v in report.variables.items()}
    assert report.variables["Center_Luminance"].distribution_label == "Lognormal"
    assert ppk["Center_Luminance"] == pytest.approx(1.787, abs=5e-4)
    assert ppk["Uniformity"] == pytest.approx(1.184, abs=5e-4)
    assert ppk["Response_Time"] == pytest.approx(1.26, abs=5e-3)
    assert {name for name, value in ppk.items() if value < 1.33} == {"Uniformity", "Response_Time"}  # below the goal


def test_sample_uses_round_arbitrary_scale():
    limits = make_sample_data.SPEC_LIMITS
    assert set(limits["LSL"].dropna()) == {80} and set(limits["USL"].dropna()) == {120}
    assert set(limits["Target"].dropna()) == {100}
