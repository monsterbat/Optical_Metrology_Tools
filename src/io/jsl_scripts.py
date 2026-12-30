"""JMP scripts: the bundled tool scripts and the scripts filled in from this program.

* ``TOOL_SCRIPTS`` are the JSL tools shipped in ``scripts/jsl`` (duplicate
  removal, outliers, Normal report, ...). They run on the data table that is
  open in JMP; ``open_in_jmp`` hands one to JMP.
* ``spec_setup_script`` writes the spec limits of this program's table as
  ``Spec Limits`` column properties.
* ``best_fit_report_script`` fills the Best Fit report template with a
  ``Process Variables`` list, either pasted from a script saved in JMP
  (``extract_process_variables``) or built from the distributions chosen here
  (``process_variables_text``).

No Qt here, so everything can be tested without a window.
"""

from __future__ import annotations

import os
import platform
import subprocess
from dataclasses import dataclass
from datetime import datetime
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from src.io import jmp_bridge
from src.utils.paths import resource_path

JSL_DIR = "scripts/jsl"


@dataclass(frozen=True)
class ToolScript:
    key: str
    label: str
    file: str
    description: str

    @property
    def path(self) -> str:
        return script_path(self.file)


# The scripts that had a button in the JMP edition, in the order of the workflow.
TOOL_SCRIPTS: List[ToolScript] = [
    ToolScript("duplicates", "Exclude duplicates (AAB rule)", "duplicate_process.jsl",
               "Marks retests in the open table: keeps the first PASS among the first three tests."),
    ToolScript("outliers", "Explore outliers", "explore_outliers.jsl",
               "Quantile range outliers for the columns you pick in JMP."),
    ToolScript("normal", "Process capability report, Normal", "jmp_pc_report_generate_normal.jsl",
               "Capability report with every column treated as Normal."),
    ToolScript("launch", "Process capability, choose columns in JMP", "best_fit_distribution.jsl",
               "Opens JMP's Process Capability launch window. Save its script to make a Best Fit report script."),
    ToolScript("export", "Export rows that are not excluded", "export_non_excluded_data.jsl",
               "Saves the rows JMP has not excluded as a CSV file."),
    ToolScript("correlation", "Correlation", "correlation_tool.jsl",
               "Scatter plot of two columns with their spec limits."),
]

SPEC_TEMPLATE = "spec_setup.jsl"
BEST_FIT_TEMPLATE = "jmp_pc_report_generate_best_fit.jsl"
SPEC_PLACEHOLDER = "// [SPEC_LIMITS_PLACEHOLDER]"
COUNT_PLACEHOLDER = "// [SUCCESS_COUNT_PLACEHOLDER]"


def script_path(file_name: str) -> str:
    return resource_path(f"{JSL_DIR}/{file_name}")


def tool(key: str) -> ToolScript:
    for t in TOOL_SCRIPTS:
        if t.key == key:
            return t
    raise KeyError(key)


def _read_template(file_name: str) -> str:
    with open(script_path(file_name), encoding="utf-8") as fh:
        return fh.read()


def _jsl_string(text: str) -> str:
    return str(text).replace("\\", "\\\\").replace('"', '\\"')


# ---------------------------------------------------------------------------
# Spec limits -> JSL column properties
# ---------------------------------------------------------------------------

def spec_limit_line(variable: str, lsl=None, usl=None, target=None, show_limits: bool = True) -> Optional[str]:
    """One ``Set Property("Spec Limits", ...)`` line, or None when there is no limit."""
    parts = [f"{k}({float(v)!r})" for k, v in (("LSL", lsl), ("USL", usl), ("Target", target)) if v is not None]
    if not parts:
        return None
    parts.append(f"Show Limits({1 if show_limits else 0})")
    return f'Column("{_jsl_string(variable)}") << Set Property("Spec Limits", {{{", ".join(parts)}}});'


def spec_setup_script(rows: Iterable[Tuple[str, Optional[float], Optional[float], Optional[float]]]) -> Tuple[str, int, int]:
    """Spec Setup script for the data table open in JMP.

    rows: (variable, LSL, USL, Target). Returns (script, variables written, variables skipped
    because they have no limit)."""
    lines, skipped = [], 0
    for variable, lsl, usl, target in rows:
        line = spec_limit_line(variable, lsl, usl, target)
        if line is None:
            skipped += 1
        else:
            lines.append(line)
    if not lines:
        raise ValueError("No variable has spec limits")
    text = _read_template(SPEC_TEMPLATE)
    if SPEC_PLACEHOLDER not in text or COUNT_PLACEHOLDER not in text:
        raise ValueError(f"{SPEC_TEMPLATE} has no placeholders")
    text = text.replace(SPEC_PLACEHOLDER, "\n".join(lines))
    text = text.replace(COUNT_PLACEHOLDER, f"success_count = {len(lines)};\nfail_count = {skipped};")
    return text, len(lines), skipped


# ---------------------------------------------------------------------------
# Best Fit report script
# ---------------------------------------------------------------------------

def extract_process_variables(jsl_text: str) -> str:
    """The inside of ``Process Variables( ... )`` in a script saved from JMP."""
    keyword = "Process Variables("
    start = jsl_text.find(keyword)
    if start == -1:
        raise ValueError("The pasted code has no Process Variables( ... ). In JMP, use Save Script on the "
                         "Process Capability report and paste that script.")
    i = start + len(keyword)
    depth = 1
    in_string = False
    while i < len(jsl_text):
        ch = jsl_text[i]
        if in_string:
            if ch == "\\":
                i += 1
            elif ch == '"':
                in_string = False
        elif ch == '"':
            in_string = True
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                inner = jsl_text[start + len(keyword):i].strip()
                if not inner:
                    raise ValueError("Process Variables( ) is empty")
                return inner
        i += 1
    raise ValueError("Unbalanced parentheses after Process Variables(")


def process_variables_text(distributions: Dict[str, str]) -> str:
    """Process Variables list for {column: distribution}; Normal gets no Dist() suffix, as in JMP."""
    if not distributions:
        raise ValueError("No variables")
    return ",\n\t".join(jmp_bridge.jsl_process_variable(col, dist) for col, dist in distributions.items())


def generate_jsl_vars_string(distributions: Dict[str, str]) -> str:
    """``myVars = { ... };`` block for {column: distribution}."""
    return "myVars = {\n\t" + process_variables_text(distributions) + "\n};"


def best_fit_report_script(process_variables: str) -> str:
    """The Best Fit report template with its myVars list replaced."""
    text = _read_template(BEST_FIT_TEMPLATE)
    start = text.find("myVars = {")
    end = text.find("};", start) if start != -1 else -1
    if start == -1 or end == -1:
        raise ValueError(f"{BEST_FIT_TEMPLATE} has no myVars = {{ ... }}; block")
    return text[:start] + "myVars = {\n\t" + process_variables.strip() + "\n};" + text[end + 2:]


# ---------------------------------------------------------------------------
# Files and JMP
# ---------------------------------------------------------------------------

def default_script_path(prefix: str, data_path: Optional[str] = None, now: Optional[datetime] = None) -> str:
    """<prefix>_<time>.jsl next to the data file, or on the Desktop (home folder if there is none)."""
    stamp = (now or datetime.now()).strftime("%Y%m%d_%H%M%S")
    if data_path and os.path.isdir(os.path.dirname(os.path.abspath(data_path))):
        folder = os.path.dirname(os.path.abspath(data_path))
    else:
        desktop = os.path.join(os.path.expanduser("~"), "Desktop")
        folder = desktop if os.path.isdir(desktop) else os.path.expanduser("~")
    return os.path.join(folder, f"{prefix}_{stamp}.jsl")


def write_script(path: str, text: str) -> str:
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return path


def open_command(path: str, jmp_path: Optional[str] = None, system: Optional[str] = None) -> Optional[List[str]]:
    """Command that opens a file in JMP, or in the default application when JMP is not installed.

    None means: use os.startfile (Windows without JMP)."""
    system = system or platform.system()
    path = os.path.abspath(path)
    if jmp_path:
        if jmp_path.endswith(".app"):
            return ["open", "-a", jmp_path, path]
        return [jmp_path, path]
    if system == "Darwin":
        return ["open", path]
    if system == "Windows":
        return None
    return ["xdg-open", path]


def not_opened_text(path: str) -> str:
    """What to tell the user when open_in_jmp returned ''."""
    return ("JMP was not found on this computer, so the file was not opened. "
            f"Open it on a computer that has JMP:\n\n{os.path.abspath(path)}")


def open_in_jmp(path: str, jmp_path: Optional[str] = None,
                popen: Optional[Callable[[Sequence[str]], object]] = None) -> str:
    """Open a file (script or data) in JMP without waiting for it.

    Returns 'JMP' or 'default application', or '' when this computer has nothing to open it with."""
    if not os.path.exists(path):
        raise FileNotFoundError(path)
    jmp = jmp_path or jmp_bridge.find_jmp()
    cmd = open_command(path, jmp)
    if cmd is None:
        if not jmp_bridge.windows_app_for(os.path.splitext(path)[1]):
            return ""
        os.startfile(os.path.abspath(path))  # type: ignore[attr-defined]  # Windows only
    else:
        (popen or subprocess.Popen)(cmd)
    return "JMP" if jmp else "default application"
