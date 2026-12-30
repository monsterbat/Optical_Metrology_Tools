"""Compare with JMP and the JMP scripts in the PySide6 windows.

No JMP on the test machine: a fake JMP writes the summary tables a real run would
write, and every command that would start JMP is recorded instead of run.
"""

import copy
import os
import re

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import pytest  # noqa: E402

pytest.importorskip("PySide6")

import shiboken6  # noqa: E402

from PySide6.QtWidgets import QApplication  # noqa: E402

from src.io import jmp_bridge as jb  # noqa: E402
from src.io import jsl_scripts  # noqa: E402
from src.qt.jmp_dialogs import BestFitScriptDialog, CompareWithJmpDialog  # noqa: E402
from src.qt.main_window import MainWindow  # noqa: E402
from src.qt.report_model import ReportModel  # noqa: E402
from src.qt.report_window import CapabilityReportWindow  # noqa: E402
from src.qt.theme import apply_theme  # noqa: E402

RNG = np.random.default_rng(1130)


def make_data(n=150):
    data = pd.DataFrame({
        "Thickness": RNG.normal(10.0, 0.4, n),
        "Gap um": RNG.lognormal(np.log(3.0), 0.15, n),
        "Flat": RNG.normal(0.0, 1.0, n),
    })
    data.loc[7, "Thickness"] = np.nan  # a missing cell: rows must still line up for JMP
    limits = pd.DataFrame({"Variable": ["Thickness", "Gap um", "Flat"], "LSL": [8.5, 1.5, -4.0],
                           "Target": [10.0, None, 0.0], "USL": [11.5, 5.0, 4.0]})
    return data, limits


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture(scope="module")
def base_report():
    data, limits = make_data()
    report = ReportModel(data, limits)
    report.select_distribution("Gap um", "lognormal")
    report.select_distribution("Thickness", "normal")
    return report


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


def jmp_tables(report, shift=0.0):
    """What JMP would export for the report: our own values (JMP agrees), optionally shifted."""
    overall, within = [], []
    for name, r in report.variables.items():
        c = r.capability
        label = name if r.selected == "normal" else f"{name} ({r.fit.name})"
        overall.append({"Process": label, "Ppk": c.ppk + shift, "Ppl": c.ppl, "Ppu": c.ppu, "Pp": c.pp,
                        "Expected % Outside": c.expected_outside})
        if c.cpk is not None:
            within.append({"Process": name, "Cpk": c.cpk, "Cp": c.cp})
    return pd.DataFrame(overall), pd.DataFrame(within)


def fake_jmp(report, shift=0.0, seen=None):
    """Stands in for jmp_bridge.run_jmp: checks the script and writes the two CSV files."""
    def run(script, jmp_path=None, timeout=0):
        text = open(script, encoding="utf-8").read()
        if seen is not None:
            seen.append(text)
        folder = os.path.dirname(script)
        overall, within = jmp_tables(report, shift)
        overall.to_csv(os.path.join(folder, jb.OVERALL_CSV), index=False)
        within.to_csv(os.path.join(folder, jb.WITHIN_CSV), index=False)
    return run


# ---------------------------------------------------------------------------
# Compare with JMP
# ---------------------------------------------------------------------------

def test_report_window_has_compare_and_script_actions(qapp, colors, track, base_report):
    w = CapabilityReportWindow(copy.deepcopy(base_report), colors, "demo.csv")
    assert w.act_compare.text() == "Compare with JMP…" and w.act_jmp_script.text() == "JMP script…"
    w.close()


def test_without_jmp_run_is_disabled(qapp, colors, track, base_report):
    dlg = CompareWithJmpDialog(None, base_report, colors, find_jmp=lambda: None)
    track(dlg)
    assert not dlg.run_button.isEnabled()
    assert "not installed" in dlg.status.text()
    assert dlg.save_button.isEnabled() and dlg.load_button.isEnabled()


def test_run_in_jmp_compares_every_value(qapp, colors, track, base_report, monkeypatch, tmp_path):
    report = copy.deepcopy(base_report)
    scripts = []
    monkeypatch.setattr(jb, "run_jmp", fake_jmp(report, seen=scripts))
    dlg = CompareWithJmpDialog(None, report, colors, find_jmp=lambda: "/Applications/JMP 19.app")
    track(dlg)
    assert dlg.run_button.isEnabled()
    table = dlg.run_in_jmp(background=False, folder=str(tmp_path))
    assert len(table) and table["Match"].all()
    assert set(table["Variable"]) == set(report.names())
    assert {"ppk", "cpk"} <= set(table["Metric"])
    assert dlg.headline.text().startswith(f"{len(table)} of {len(table)} values match")
    script = scripts[0]
    assert ':Name( "Gap um" ) & Dist( Lognormal )' in script   # the distribution chosen in the report
    assert ':Name( "Thickness" )' in script and ':Name( "Thickness" ) & Dist' not in script  # Normal: no suffix
    sent = pd.read_csv(tmp_path / "capability_data.csv")
    assert list(sent.columns) == report.names()
    assert np.allclose(sent["Gap um"], report.data["Gap um"])  # same rows, same order
    assert sent["Thickness"].isna().sum() == 1


def test_run_in_jmp_in_the_background(qapp, colors, track, base_report, monkeypatch, tmp_path):
    report = copy.deepcopy(base_report)
    monkeypatch.setattr(jb, "run_jmp", fake_jmp(report))
    dlg = CompareWithJmpDialog(None, report, colors, find_jmp=lambda: "/Applications/JMP 19.app")
    track(dlg)
    dlg.run_in_jmp(folder=str(tmp_path))
    assert dlg.background.busy or dlg.table is not None
    assert dlg.background.wait(60)
    assert dlg.table is not None and dlg.table["Match"].all()
    assert dlg.run_button.isEnabled()


def test_mismatch_is_flagged(qapp, colors, track, base_report, monkeypatch, tmp_path):
    report = copy.deepcopy(base_report)
    monkeypatch.setattr(jb, "run_jmp", fake_jmp(report, shift=0.05))
    dlg = CompareWithJmpDialog(None, report, colors, find_jmp=lambda: "/Applications/JMP 19.app")
    track(dlg)
    table = dlg.run_in_jmp(background=False, folder=str(tmp_path))
    bad = table[~table["Match"]]
    assert set(bad["Metric"]) == {"ppk"} and len(bad) == len(report.names())
    assert dlg.headline.text().startswith(f"{len(table) - len(bad)} of {len(table)}")
    texts = [dlg.grid.item(i, 5).text() for i in range(dlg.grid.rowCount())]
    assert texts.count("NO") == len(bad)


def test_jmp_failure_is_reported(qapp, colors, track, base_report, monkeypatch, tmp_path):
    def broken(script, jmp_path=None, timeout=0):
        raise RuntimeError("JMP exited with code 1")
    monkeypatch.setattr(jb, "run_jmp", broken)
    dlg = CompareWithJmpDialog(None, copy.deepcopy(base_report), colors, find_jmp=lambda: "/x/JMP.app")
    track(dlg)
    assert dlg.run_in_jmp(background=False, folder=str(tmp_path)) is None
    assert dlg.headline.text() == "JMP run failed" and "code 1" in dlg.source.text()


def test_save_script_then_load_results(qapp, colors, track, base_report, tmp_path):
    report = copy.deepcopy(base_report)
    dlg = CompareWithJmpDialog(None, report, colors, find_jmp=lambda: None)
    track(dlg)
    files = dlg.save_package(str(tmp_path))
    script = open(files["script"], encoding="utf-8").read()
    assert "Quit(" not in script  # run by hand on another computer: JMP stays open
    assert "Dist( Lognormal )" in script and 'LSL( 1.5 )' in script
    overall, within = jmp_tables(report)
    overall.to_csv(files["overall"], index=False)
    within.to_csv(files["within"], index=False)
    table = dlg.load_results([files["overall"], files["within"]])
    assert table["Match"].all() and dlg.export_button.isEnabled()
    out = dlg.export_csv(str(tmp_path / "ours_vs_jmp.csv"))
    assert len(pd.read_csv(out)) == len(table)


# ---------------------------------------------------------------------------
# JMP scripts
# ---------------------------------------------------------------------------

def test_tool_scripts_exist_and_open_in_jmp(qapp, colors, track, launched, monkeypatch):
    monkeypatch.setattr(jb, "find_jmp", lambda: "/Applications/JMP 19.app")
    w = MainWindow(colors)
    labels = [a.text() for a in w.jmp_menu.actions()]
    assert "Open this data in JMP" in labels and "Best Fit report script from JMP code…" in labels
    for t in jsl_scripts.TOOL_SCRIPTS:
        assert os.path.isfile(t.path), t.file
        assert w.open_tool_script(t.key) == "JMP"
        assert launched[-1] == ["open", "-a", "/Applications/JMP 19.app", os.path.abspath(t.path)]
    w.close()


def test_open_commands_per_system(tmp_path):
    f = str(tmp_path / "a.jsl")
    assert jsl_scripts.open_command(f, r"C:\Program Files\JMP\JMP\19\jmp.exe", "Windows") == \
        [r"C:\Program Files\JMP\JMP\19\jmp.exe", f]
    assert jsl_scripts.open_command(f, None, "Darwin") == ["open", f]
    assert jsl_scripts.open_command(f, None, "Windows") is None
    assert jsl_scripts.open_command(f, None, "Linux") == ["xdg-open", f]


def test_open_data_in_jmp(qapp, colors, track, launched, monkeypatch, tmp_path):
    monkeypatch.setattr(jb, "find_jmp", lambda: None)
    data, limits = make_data()
    path = tmp_path / "d.csv"
    data.to_csv(path, index=False)
    w = MainWindow(colors)
    assert not w.act_open_in_jmp.isEnabled()
    w.open_path(str(path))
    assert w.act_open_in_jmp.isEnabled()
    assert w.open_data_in_jmp() == "default application"
    assert launched[-1][-1] == os.path.abspath(path)
    w.close()


def test_spec_limits_script_from_the_table(qapp, colors, track, launched, tmp_path):
    data, _ = make_data()
    data['Odd "name"'] = data["Flat"]
    path = tmp_path / "d.csv"
    data.to_csv(path, index=False)
    w = MainWindow(colors)
    w.open_path(str(path))
    assert not w.act_spec_script.isEnabled()  # no limits yet
    w.model.set_spec("Thickness", 8.5, 11.5, 10.0)
    w.model.set_spec('Odd "name"', None, 4.0, None)
    w.refresh()
    assert w.act_spec_script.isEnabled()
    out = w.write_spec_script(str(tmp_path / "spec.jsl"))
    text = open(out, encoding="utf-8").read()
    assert 'Column("Thickness") << Set Property("Spec Limits", {LSL(8.5), USL(11.5), Target(10.0), Show Limits(1)});' in text
    assert 'Column("Odd \\"name\\"") << Set Property("Spec Limits", {USL(4.0), Show Limits(1)});' in text
    assert "success_count = 2;" in text and jsl_scripts.SPEC_PLACEHOLDER not in text
    assert launched[-1][-1] == os.path.abspath(out)
    with pytest.raises(ValueError):
        jsl_scripts.spec_setup_script([("A", None, None, None)])
    w.close()


SAVED_FROM_JMP = '''Process Capability(
\tProcess Variables( :Thickness, :Name( "Gap (um)" ) & Dist( Lognormal ), :Flat & Dist( Johnson ) ),
\tMoving Range Method( Average of Moving Ranges ),
\tIndividual Detail Reports( 1 )
);'''


def test_extract_process_variables():
    inner = jsl_scripts.extract_process_variables(SAVED_FROM_JMP)
    assert inner == ':Thickness, :Name( "Gap (um)" ) & Dist( Lognormal ), :Flat & Dist( Johnson )'
    with pytest.raises(ValueError, match="Process Variables"):
        jsl_scripts.extract_process_variables("Distribution( Y( :A ) )")
    with pytest.raises(ValueError, match="Unbalanced"):
        jsl_scripts.extract_process_variables("Process Variables( :A & Dist( Gamma )")


def test_best_fit_script_keeps_the_template(tmp_path):
    template = open(jsl_scripts.script_path(jsl_scripts.BEST_FIT_TEMPLATE), encoding="utf-8").read()
    text = jsl_scripts.best_fit_report_script(":A & Dist( Gamma ),\n\t:B")
    assert "myVars = {\n\t:A & Dist( Gamma ),\n\t:B\n};" in text
    assert ":Variable_A" not in text
    head, tail = template.split("myVars = {", 1)
    assert text.startswith(head) and text.endswith(tail.split("};", 1)[1])


def test_best_fit_dialog_from_pasted_code(qapp, colors, track, launched, tmp_path):
    dlg = BestFitScriptDialog(None, colors, str(tmp_path / "data.csv"))
    track(dlg)
    dlg.code.setPlainText("not a JMP script")
    with pytest.raises(ValueError):
        dlg.generate(str(tmp_path / "x.jsl"))
    dlg.code.setPlainText(SAVED_FROM_JMP)
    out = dlg.generate(str(tmp_path / "bf.jsl"))
    text = open(out, encoding="utf-8").read()
    assert ':Name( "Gap (um)" ) & Dist( Lognormal )' in text and "pc_r1 = Eval(" in text
    assert launched[-1][-1] == os.path.abspath(out)
    dlg.launch_button.click()
    assert launched[-1][-1] == os.path.abspath(jsl_scripts.tool("launch").path)


def test_report_window_saves_best_fit_script(qapp, colors, track, base_report, launched, tmp_path):
    w = CapabilityReportWindow(copy.deepcopy(base_report), colors, "demo.csv", str(tmp_path / "demo.csv"))
    out = w.save_jmp_script(str(tmp_path / "report.jsl"))
    text = open(out, encoding="utf-8").read()
    block = re.search(r"myVars = \{\n(.*?)\n\};", text, re.S).group(1)
    assert ':Name( "Gap um" ) & Dist( Lognormal )' in block
    assert ':Name( "Thickness" )' in block and "Thickness\" ) & Dist" not in block
    flat = w.report.variables["Flat"]
    expected = jb.jsl_process_variable("Flat", flat.selected)
    assert expected in block
    assert launched[-1][-1] == os.path.abspath(out)
    w.close()


def test_windows_without_jmp_says_so(qapp, colors, track, base_report, launched, monkeypatch, tmp_path):
    """No JMP and no program for .jsl: scripts are still saved, nothing is started, and a message says why."""
    from PySide6.QtWidgets import QMessageBox
    shown = []
    monkeypatch.setattr(QMessageBox, "information", lambda parent, title, text: shown.append((title, text)))
    monkeypatch.setattr(jb, "find_jmp", lambda: None)
    monkeypatch.setattr(jb, "windows_app_for", lambda extension: None)
    monkeypatch.setattr(jsl_scripts.platform, "system", lambda: "Windows")
    data, _ = make_data()
    csv = tmp_path / "d.csv"
    data.to_csv(csv, index=False)
    w = MainWindow(colors)
    w.open_path(str(csv))
    w.model.set_spec("Thickness", 8.5, 11.5, 10.0)
    report = CapabilityReportWindow(copy.deepcopy(base_report), colors, "demo.csv", str(csv))
    dlg = BestFitScriptDialog(None, colors, str(csv))
    track(dlg)
    dlg.code.setPlainText(SAVED_FROM_JMP)
    spec, best, rep = (str(tmp_path / f"{n}.jsl") for n in ("spec", "best", "rep"))
    steps = [(lambda: w.open_data_in_jmp(), str(csv)),
             (lambda: w.open_tool_script("launch"), jsl_scripts.tool("launch").path),
             (lambda: w.write_spec_script(spec), spec), (lambda: dlg.generate(best), best),
             (lambda: dlg.launch_button.click(), jsl_scripts.tool("launch").path),
             (lambda: report.save_jmp_script(rep), rep)]
    for n, (press, path) in enumerate(steps, 1):
        press()
        assert len(shown) == n and "JMP was not found" in shown[-1][1] and os.path.abspath(path) in shown[-1][1]
    assert all(os.path.getsize(p) for p in (spec, best, rep)) and launched == []
    w.close()
    report.close()


def test_default_script_path_next_to_the_data(tmp_path):
    from datetime import datetime
    p = jsl_scripts.default_script_path("spec_setup", str(tmp_path / "d.csv"), datetime(2026, 11, 30, 9, 5, 1))
    assert p == str(tmp_path / "spec_setup_20261130_090501.jsl")
    assert os.path.dirname(jsl_scripts.default_script_path("x", None)) in (
        os.path.join(os.path.expanduser("~"), "Desktop"), os.path.expanduser("~"))


def test_report_stays_open_while_jmp_runs(qapp, colors, track, base_report, monkeypatch, tmp_path):
    import threading
    from PySide6.QtWidgets import QMessageBox
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    release = threading.Event()
    report = copy.deepcopy(base_report)

    def slow_jmp(script, jmp_path=None, timeout=0):
        release.wait(30)
        fake_jmp(report)(script)
    monkeypatch.setattr(jb, "run_jmp", slow_jmp)
    monkeypatch.setattr(jb, "find_jmp", lambda: "/Applications/JMP 19.app")
    w = CapabilityReportWindow(report, colors, "demo.csv")
    track(w)
    w.show()
    dlg = w.compare_with_jmp()
    dlg.run_in_jmp(folder=str(tmp_path))
    assert dlg.background.busy
    assert w.close() is False and w.isVisible()   # refused while JMP runs
    release.set()
    assert dlg.background.wait(30) and dlg.table["Match"].all()
    assert w.close() is True
