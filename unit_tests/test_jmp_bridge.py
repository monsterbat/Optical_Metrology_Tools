"""JMP script generation, result import and the side-by-side comparison."""

import os
import subprocess

import numpy as np
import pandas as pd
import pytest

from src.core import capability_engine as ce
from src.io import jmp_bridge as jb
from src.io.jsl_scripts import generate_jsl_vars_string


def test_every_engine_distribution_has_a_jsl_name():
    for key in ce.BEST_FIT_ORDER_19:
        assert key in jb.JSL_DIST
        assert jb.jsl_dist_name(ce.DISPLAY_NAMES[key]) == jb.JSL_DIST[key]
    assert jb.jsl_dist_name("normal") is None  # Normal is the default: no Dist() suffix
    assert jb.jsl_dist_name("sev") == "Smallest Extreme Value"
    assert jb.jsl_dist_name("Johnson Su (approx.)") == "Johnson"
    assert jb.jsl_dist_name("Mixture of 2 Normals (approx.)") == jb.JSL_DIST["mixture2"]


def test_unknown_distribution_is_an_error_not_normal():
    with pytest.raises(KeyError):
        jb.jsl_dist_name("Gamma (Notebook)")


def test_best_fit_jsl_vars_quote_column_names():
    text = generate_jsl_vars_string({"Lv center": "Lognormal", 'odd"name': "SHASH", "N": "Normal"})
    assert ':Name( "Lv center" ) & Dist( Lognormal )' in text
    assert ':Name( "N" )' in text and "Dist( None )" not in text
    assert ':Name( "odd\\"name" ) & Dist( SHASH )' in text


def test_capability_script_contents(tmp_path):
    specs = [jb.VariableSpec("A", "lognormal", lsl=3, usl=25, target=10),
             jb.VariableSpec("B", "normal", usl=9.5)]
    jsl = jb.build_capability_jsl(str(tmp_path / "data.csv"), specs, str(tmp_path))
    assert jsl.startswith("//!\n")  # runs when opened
    assert f'Open( "{(tmp_path / "data.csv").as_posix()}" )' in jsl
    assert 'Set Property( "Spec Limits", {LSL( 3.0 ), USL( 25.0 ), Target( 10.0 ), Show Limits( 1 )} )' in jsl
    assert 'Set Property( "Spec Limits", {USL( 9.5 ), Show Limits( 1 )} )' in jsl
    assert ':Name( "A" ) & Dist( Lognormal )' in jsl
    assert ':Name( "B" ) ),' in jsl or ':Name( "B" ) )' in jsl  # Normal: no Dist() suffix
    assert 'Spec Limits Dialog( "No (skip columns with no spec limits)" )' in jsl  # never blocks unattended runs
    assert "Moving Range Method( Average of Moving Ranges )" in jsl
    assert jb.OVERALL_TABLE in jsl and jb.WITHIN_TABLE in jsl
    assert (tmp_path / jb.OVERALL_CSV).as_posix() in jsl
    assert jsl.rstrip().endswith('Quit( "No Save" );')


def test_package_for_another_computer_keeps_row_order(tmp_path):
    df = pd.DataFrame({"A": [3.0, 1.0, 2.0], "B": [5.0, 6.0, 4.0], "unused": [0, 0, 0]})
    files = jb.write_jmp_package(df, [jb.VariableSpec("A"), jb.VariableSpec("B", "gamma")], str(tmp_path))
    back = pd.read_csv(files["data"])
    assert list(back.columns) == ["A", "B"]
    assert back["A"].tolist() == [3.0, 1.0, 2.0]
    script = open(files["script"], encoding="utf-8").read()
    assert "Quit(" not in script  # someone else's JMP session stays open
    assert "Dist( Best Fit )" in script and "Dist( Gamma )" in script


def _fake_jmp_export(path, rows):
    pd.DataFrame(rows).to_csv(path, index=False)
    return str(path)


def test_read_and_compare(tmp_path):
    x = np.random.default_rng(3).lognormal(0.0, 0.35, 200)
    cap = ce.capability(x, ce.fit_lognormal(x), lsl=0.4, usl=2.6, target=1.0)
    ours = {"B": cap.as_dict()}
    overall = _fake_jmp_export(tmp_path / "o.csv", [{
        "Process": "B (Lognormal)", "LSL": 0.4, "Target": 1.0, "USL": 2.6, "Sample Mean": x.mean(),
        "Ppk": round(cap.ppk, 6), "Ppl": round(cap.ppl, 6), "Ppu": round(cap.ppu, 6) + 0.01,
        "Pp": round(cap.pp, 6), "Cpm": round(cap.cpm, 6),
        "Expected % Outside": round(cap.expected_outside, 6), "Observed % Outside": cap.observed_outside}])
    table = jb.compare(ours, [jb.read_jmp_summary(overall)])
    by_metric = table.set_index("Metric")
    assert by_metric.loc["ppk", "Match"] and by_metric.loc["pp", "Match"]
    assert not by_metric.loc["ppu", "Match"]  # 0.01 apart is reported, not hidden
    assert set(table["Variable"]) == {"B"}


def test_find_jmp_override(tmp_path, monkeypatch):
    fake = tmp_path / "jmp.exe"
    fake.write_text("")
    monkeypatch.setenv("OMT_JMP_PATH", str(fake))
    assert jb.find_jmp() == str(fake)


def test_run_jmp_commands(monkeypatch):
    calls = []
    monkeypatch.setattr(subprocess, "run", lambda cmd, check, timeout: calls.append(cmd))
    jb.run_jmp("/tmp/s.jsl", r"C:\Program Files\JMP\JMPPRO\19\jmp.exe")
    jb.run_jmp("/tmp/s.jsl", "/Applications/JMP 19.app")
    assert calls[0] == [r"C:\Program Files\JMP\JMPPRO\19\jmp.exe", os.path.abspath("/tmp/s.jsl")]
    assert calls[1] == ["open", "-g", "-W", "-a", "/Applications/JMP 19.app", os.path.abspath("/tmp/s.jsl")]


def test_jmp_outside_the_usual_folders_is_found_on_windows(monkeypatch):
    monkeypatch.delenv("OMT_JMP_PATH", raising=False)
    monkeypatch.setattr(jb.platform, "system", lambda: "Windows")
    monkeypatch.setattr(jb.glob, "glob", lambda pattern: [])
    for app, found in ((r"D:/Apps/JMP/jmp.exe", True), ("C:/Windows/notepad.exe", False), (None, False)):
        monkeypatch.setattr(jb, "windows_app_for", lambda extension, app=app: app)
        assert jb.find_jmp() == (app if found else None)


@pytest.mark.skipif(jb.platform.system() != "Windows", reason="asks Windows")
def test_windows_app_for_real_file_types():
    assert os.path.isfile(jb.windows_app_for(".txt"))
    assert jb.windows_app_for(".no_such_type_omt") is None


def test_run_without_jmp_raises(monkeypatch):
    monkeypatch.delenv("OMT_JMP_PATH", raising=False)
    monkeypatch.setattr(jb, "find_jmp", lambda: None)
    with pytest.raises(FileNotFoundError):
        jb.run_jmp("/tmp/s.jsl")


def test_round_trip_with_simulated_jmp(tmp_path, monkeypatch):
    """Simulates JMP writing its CSVs so the whole run-and-compare path is exercised."""
    rng = np.random.default_rng(5)
    df = pd.DataFrame({"N": rng.normal(10, 1, 120)})
    specs = [jb.VariableSpec("N", "normal", lsl=7, usl=13)]
    cap = ce.capability(df["N"].to_numpy(), ce.fit_normal(df["N"]), 7, 13)

    def fake_run(script, jmp_path=None, timeout=0):
        assert os.path.exists(script)
        _fake_jmp_export(tmp_path / jb.OVERALL_CSV, [{"Process": "N", "Ppk": cap.ppk, "Pp": cap.pp}])
        _fake_jmp_export(tmp_path / jb.WITHIN_CSV, [{"Process": "N", "Cpk": cap.cpk, "Cp": cap.cp}])

    monkeypatch.setattr(jb, "run_jmp", fake_run)
    tables = jb.run_capability_in_jmp(df, specs, str(tmp_path), jmp_path="x")
    table = jb.compare({"N": cap.as_dict()}, list(tables.values()))
    assert set(table["Metric"]) == {"ppk", "pp", "cpk", "cp"} and table["Match"].all()
