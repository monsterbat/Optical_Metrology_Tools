"""Report-grade figures and file export, free of Qt.

Uses matplotlib's object API (Figure, no pyplot), so the same figures can be
shown inside the PySide6 windows (FigureCanvasQTAgg) and written to PDF, PNG
or an Excel sheet without touching any GUI backend.
"""

from __future__ import annotations

import io
import math
import os
import re
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.figure import Figure
from matplotlib.patches import Rectangle
from scipy import stats

# Column names can be Chinese or Japanese. matplotlib's own DejaVu Sans has no CJK glyphs, so add the
# first CJK fonts installed on this machine as fallbacks (per-glyph fallback, matplotlib >= 3.6).
CJK_FONTS = ("Microsoft JhengHei", "Heiti TC", "Hiragino Sans", "Arial Unicode MS", "Noto Sans CJK TC",
             "Noto Sans TC", "Microsoft YaHei", "Yu Gothic", "Meiryo", "Songti SC")


def _use_cjk_fallback() -> List[str]:
    from matplotlib import font_manager, rcParams
    installed = {f.name for f in font_manager.fontManager.ttflist}
    found = [f for f in CJK_FONTS if f in installed][:2]
    if found:  # an explicit family list is what enables the fallback; the generic "sans-serif" resolves to one font
        rcParams["font.family"] = ["DejaVu Sans"] + found
        rcParams["axes.unicode_minus"] = False
    return found


FALLBACK_FONTS = _use_cjk_fallback()

C = dict(text="#1d1f24", dim="#5c5f68", line="#d7d9de", accent="#1c4f96", bar="#9db7dc",
         bar_low="#c98a1a", spec="#b26a00", target="#5c5f68", header="#eef0f3", warn="#8a5300")

SpecFn = Callable[[str], Tuple[Optional[float], Optional[float], Optional[float]]]  # name -> (lsl, usl, target)


def _fig(w: float, h: float) -> Figure:
    fig = Figure(figsize=(w, h), dpi=100, layout="constrained")
    FigureCanvasAgg(fig)  # lets savefig work without any GUI
    return fig


def _num(v, d=3) -> str:
    if v is None:
        return "-"
    try:
        v = float(v)
    except (TypeError, ValueError):
        return str(v)
    return "-" if not math.isfinite(v) else f"{v:.{d}f}"


def _g(v) -> str:
    if v is None:
        return "-"
    try:
        v = float(v)
    except (TypeError, ValueError):
        return str(v)
    return "-" if not math.isfinite(v) else f"{v:.6g}"


def _table(ax, header: Sequence[str], rows: Sequence[Sequence[str]], col_widths=None, font=8.5,
           highlight: Optional[Callable[[int, int], bool]] = None, left_cols: Sequence[int] = (0,)):
    ax.axis("off")
    if col_widths is None:  # share the width by the longest text in each column so long names do not overlap
        lens = [max([len(str(h))] + [len(str(r[i])) for r in rows]) + 2 for i, h in enumerate(header)]
        col_widths = [v / sum(lens) for v in lens]
    t = ax.table(cellText=[list(r) for r in rows], colLabels=list(header), loc="upper center",
                 cellLoc="right", colLoc="center", colWidths=col_widths)
    t.auto_set_font_size(False)
    t.set_fontsize(font)
    t.scale(1, 1.25)
    for (r, c), cell in t.get_celld().items():
        cell.set_edgecolor(C["line"])
        if r == 0:
            cell.set_facecolor(C["header"])
            cell.set_text_props(weight="bold", color=C["text"])
        elif highlight and highlight(r - 1, c):
            cell.set_text_props(weight="bold", color=C["warn"])
        if c in left_cols and r > 0:
            cell.set_text_props(ha="left")
            cell._loc = "left"
    return t


def _spec_lines(ax, lsl, usl, target, vertical=True, labels=True):
    for name, value, color, style in (("LSL", lsl, C["spec"], "--"), ("Target", target, C["target"], ":"),
                                      ("USL", usl, C["spec"], "--")):
        if value is None:
            continue
        if vertical:
            ax.axvline(value, color=color, ls=style, lw=1.3)
            if labels:
                ax.annotate(name, (value, 1), xycoords=("data", "axes fraction"), xytext=(3, -12),
                            textcoords="offset points", color=color, fontsize=8)
        else:
            ax.axhline(value, color=color, ls=style, lw=1.3)
            if labels:
                ax.annotate(name, (1, value), xycoords=("axes fraction", "data"), xytext=(-3, 3),
                            textcoords="offset points", color=color, fontsize=8, ha="right")


def _style(ax):
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.tick_params(labelsize=8, colors=C["text"])
    ax.grid(alpha=0.25)


# ---------------------------------------------------------------------------
# Capability report figures
# ---------------------------------------------------------------------------

def summary_figure(report) -> Figure:
    from src.qt.report_model import ReportModel
    cols = ReportModel.SUMMARY_COLUMNS
    raw = report.summary_rows()
    rows = [[str(r[0]), str(r[1]), _g(r[2]), _g(r[3]), _g(r[4]), str(r[5]), _g(r[6]), _g(r[7]),
             _num(r[8]), _num(r[9]), _num(r[10], 4), _num(r[11], 4)] for r in raw]
    fig = _fig(11, 0.75 + 0.3 * max(len(rows), 1))
    ax = fig.add_subplot()
    ppk_col = cols.index("Ppk")
    goal = report.goal
    low = {i for i, r in enumerate(raw) if r[ppk_col] is not None and r[ppk_col] < goal}
    _table(ax, cols, rows, highlight=lambda r, c: c == ppk_col and r in low, font=8, left_cols=(0, 1))
    fig.suptitle(f"Overall Sigma Capability Summary  (Ppk goal {goal:.2f})", fontsize=11, weight="bold", x=0.01, ha="left")
    return fig


def index_figure(report) -> Figure:
    names = report.names()
    vals = [report.variables[n].capability.ppk or 0.0 for n in names]
    fig = _fig(11, 1.0 + 0.4 * max(len(names), 1))
    ax = fig.add_subplot()
    colors = [C["bar_low"] if v < report.goal else C["accent"] for v in vals]
    ax.barh(range(len(names)), vals, color=colors, height=0.6)
    ax.axvline(report.goal, color=C["dim"], ls="--", lw=1)
    ax.annotate(f"goal {report.goal:.2f}", (report.goal, 1), xycoords=("data", "axes fraction"),
                xytext=(3, -12), textcoords="offset points", color=C["dim"], fontsize=8)
    for i, v in enumerate(vals):
        ax.annotate(f"{v:.2f}", (max(v, 0), i), xytext=(3, 0), textcoords="offset points", va="center", fontsize=8)
    ax.set_yticks(range(len(names)), names)
    ax.set_ylim(len(names) - 0.4, -1.3)  # top to bottom, with an empty band on top for the goal label
    ax.set_xlim(min([0.0] + [v * 1.15 for v in vals]), max([report.goal * 1.2] + [v * 1.15 for v in vals]))
    ax.set_xlabel("Ppk")
    _style(ax)
    fig.suptitle("Capability Index Plot", fontsize=11, weight="bold", x=0.01, ha="left")
    return fig


def index_rows(r) -> List[Tuple[str, Optional[float]]]:
    """The index rows of a detail section, the same rows the report window shows."""
    cap = r.capability
    rows = [("Ppk", cap.ppk), ("Ppl", cap.ppl), ("Ppu", cap.ppu), ("Pp", cap.pp), ("Cpm", cap.cpm)]
    if r.fit.key == "normal":
        rows += [("Cpk (within)", cap.cpk), ("Cpl (within)", cap.cpl), ("Cpu (within)", cap.cpu), ("Cp (within)", cap.cp)]
    return rows


def detail_figure(report, name: str) -> Figure:
    r = report.variables[name]
    cap, fit = r.capability, r.fit
    fig = _fig(11, 5.2)
    gs = fig.add_gridspec(2, 2, width_ratios=[1.6, 1], height_ratios=[1, 1])
    ax = fig.add_subplot(gs[:, 0])
    x = r.values
    specs = [v for v in (r.lsl, r.usl, r.target) if v is not None]
    lo, hi = min([x.min()] + specs), max([x.max()] + specs)
    pad = (hi - lo) * 0.06 or 1.0
    bins = int(np.clip(np.sqrt(len(x)) * 1.5, 10, 40))
    ax.hist(x, bins=bins, density=True, color=C["bar"], edgecolor="white", linewidth=0.5)
    xs = np.linspace(lo - pad, hi + pad, 400)
    ys = np.asarray(fit.pdf(xs), float)
    ax.plot(xs, np.where(np.isfinite(ys), ys, np.nan), color=C["accent"], lw=2, label=fit.name)
    _spec_lines(ax, r.lsl, r.usl, r.target)
    ax.set_xlim(lo - pad, hi + pad)
    ax.set_xlabel(name)
    _style(ax)
    _table(fig.add_subplot(gs[0, 1]), ["Index", "Estimate"], [[k, _num(v)] for k, v in index_rows(r)],
           col_widths=[0.5, 0.5], font=8)
    non = [["Below LSL", _num(cap.observed_below, 4), _num(cap.expected_below, 4)],
           ["Above USL", _num(cap.observed_above, 4), _num(cap.expected_above, 4)],
           ["Total outside", _num(cap.observed_outside, 4), _num(cap.expected_outside, 4)]]
    axn = fig.add_subplot(gs[1, 1])
    _table(axn, ["Portion", "Observed %", "Expected %"], non, col_widths=[0.4, 0.3, 0.3])
    axn.text(0, 0.12, f"N {cap.n} · Mean {_g(cap.mean)} · Std Dev {_g(cap.std)}\nParameters: {fit.params_text(6)}"
             + (f"\nWithin sigma (moving range): {_g(cap.within_sigma)}" if cap.within_sigma else "")
             + ("\napprox.: JMP does not publish this estimator; confirm in JMP." if fit.approximate else ""),
             transform=axn.transAxes, fontsize=7.5, color=C["dim"], va="top", wrap=True)
    fig.suptitle(f"{name} ({fit.name}) Capability", fontsize=11, weight="bold", x=0.01, ha="left")
    return fig


def _safe(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", name).strip("_") or "variable"


def export_pdf(report, path: str, names: Optional[Iterable[str]] = None) -> int:
    names = list(names) if names is not None else report.names()
    pages = 0
    with PdfPages(path) as pdf:
        for fig in [summary_figure(report), index_figure(report)] + [detail_figure(report, n) for n in names]:
            pdf.savefig(fig)
            pages += 1
        meta = pdf.infodict()
        meta["Title"] = "Process Capability Report"
        meta["Creator"] = "Optical Metrology Tools"
    return pages


def export_pngs(report, folder: str, names: Optional[Iterable[str]] = None, dpi: int = 150) -> List[str]:
    os.makedirs(folder, exist_ok=True)
    names = list(names) if names is not None else report.names()
    out = []
    for fname, fig in [("summary.png", summary_figure(report)), ("capability_index_plot.png", index_figure(report))] + \
            [(f"{_safe(n)}.png", detail_figure(report, n)) for n in names]:
        path = os.path.join(folder, fname)
        fig.savefig(path, dpi=dpi)
        out.append(path)
    return out


def export_excel_with_charts(report, path: str, names: Optional[Iterable[str]] = None) -> str:
    """Excel report (tables) plus a Charts sheet with the same figures as the PDF."""
    from openpyxl import load_workbook
    from openpyxl.drawing.image import Image as XLImage
    from src.core.pc_calculator import ProcessCapabilityCalculator
    names = list(names) if names is not None else report.names()
    out = ProcessCapabilityCalculator(report.jmp_version).generate_excel_report(report.excel_results(), path)
    if not out:
        raise RuntimeError("Excel report could not be written")
    wb = load_workbook(out)
    ws = wb.create_sheet("Charts")
    row = 1
    for fig in [index_figure(report)] + [detail_figure(report, n) for n in names]:
        buf = io.BytesIO()
        fig.savefig(buf, format="png", dpi=90)
        buf.seek(0)
        img = XLImage(buf)
        ws.add_image(img, f"A{row}")
        row += int(img.height / 20) + 2
    wb.save(out)
    return out


# ---------------------------------------------------------------------------
# Box plots
# ---------------------------------------------------------------------------

def box_stats(x: np.ndarray, lsl=None, usl=None) -> Dict[str, float]:
    x = np.asarray(x, float)
    x = x[np.isfinite(x)]
    out = 0
    if lsl is not None:
        out += int((x < lsl).sum())
    if usl is not None:
        out += int((x > usl).sum())
    return {"N": len(x), "Mean": float(x.mean()), "Median": float(np.median(x)), "Std Dev": float(x.std(ddof=1)) if len(x) > 1 else float("nan"),
            "Min": float(x.min()), "Max": float(x.max()), "Out of spec %": out / len(x) * 100 if len(x) else 0.0}


def _box_on(ax, x, lsl, usl, target, vertical, violin, label, stats_box):
    if violin and len(x) > 2:
        parts = ax.violinplot(x, positions=[0], vert=vertical, showextrema=False, widths=0.8)
        for b in parts["bodies"]:
            b.set_facecolor(C["bar"])
            b.set_edgecolor(C["accent"])
            b.set_alpha(0.35)
    ax.boxplot(x, positions=[0], vert=vertical, widths=0.35, notch=len(x) >= 10, patch_artist=True,
               boxprops=dict(facecolor="white", edgecolor=C["text"]), medianprops=dict(color=C["accent"], lw=2),
               flierprops=dict(marker="o", markersize=4, markeredgecolor=C["text"]), showmeans=True,
               meanprops=dict(marker="D", markersize=4, markerfacecolor=C["spec"], markeredgecolor=C["spec"]))
    _spec_lines(ax, lsl, usl, target, vertical=not vertical)
    if vertical:
        ax.set_xticks([0], [label])
    else:
        ax.set_yticks([0], [label])
    if stats_box:
        s = box_stats(x, lsl, usl)
        text = "\n".join(f"{k:<14}{v if k == 'N' else (_num(v, 2) if k.endswith('%') else _g(v))}" for k, v in s.items())
        ax.text(0.02, 0.98, text, transform=ax.transAxes, fontsize=7.5, family="monospace", va="top",
                bbox=dict(boxstyle="round", facecolor="white", edgecolor=C["line"], alpha=0.9))
    _style(ax)


def box_figure(data: pd.DataFrame, variables: Sequence[str], spec: SpecFn, mode: str = "single",
               vertical: bool = True, violin: bool = True, show_stats: bool = True) -> Tuple[Figure, List[str]]:
    """mode: 'single' (first variable), 'multiple' (one panel each), 'normalized' (JMP Capability Box Plot).

    Returns the figure and notes (e.g. variables skipped in normalized mode)."""
    variables = [v for v in variables if v in data.columns]
    notes: List[str] = []
    if not variables:
        fig = _fig(8, 5)
        fig.add_subplot().text(0.5, 0.5, "Select at least one variable", ha="center", va="center")
        return fig, ["no variables selected"]
    if mode == "single":
        name = variables[0]
        x = pd.to_numeric(data[name], errors="coerce").dropna().to_numpy(float)
        lsl, usl, target = spec(name)
        fig = _fig(8, 6)
        _box_on(fig.add_subplot(), x, lsl, usl, target, vertical, violin, name, show_stats)
        fig.suptitle(f"Box Plot: {name}", fontsize=11, weight="bold", x=0.01, ha="left")
        if len(variables) > 1:
            notes.append(f"single mode shows {name}; choose Multiple to see all {len(variables)}")
        return fig, notes
    if mode == "multiple":
        n = len(variables)
        ncol = min(3, n)
        nrow = math.ceil(n / ncol)
        fig = _fig(4 * ncol, 3.6 * nrow)
        for i, name in enumerate(variables):
            x = pd.to_numeric(data[name], errors="coerce").dropna().to_numpy(float)
            lsl, usl, target = spec(name)
            _box_on(fig.add_subplot(nrow, ncol, i + 1), x, lsl, usl, target, vertical, violin, name, False)
        fig.suptitle(f"Box Plots: {n} variables", fontsize=11, weight="bold", x=0.01, ha="left")
        return fig, notes
    # normalized: (x - center) / (USL - LSL), center = target or midpoint; limits land on -0.5 and +0.5
    series, labels = [], []
    for name in variables:
        lsl, usl, target = spec(name)
        if lsl is None or usl is None:
            notes.append(f"{name} skipped (needs both LSL and USL)")
            continue
        center = target if target is not None else (lsl + usl) / 2
        x = pd.to_numeric(data[name], errors="coerce").dropna().to_numpy(float)
        series.append((x - center) / (usl - lsl))
        labels.append(name)
    fig = _fig(max(6, 1.2 * len(labels) + 3), 5.5)
    ax = fig.add_subplot()
    if series:
        ax.boxplot(series, vert=vertical, widths=0.5, patch_artist=True,
                   boxprops=dict(facecolor=C["bar"], edgecolor=C["text"]), medianprops=dict(color=C["accent"], lw=2),
                   flierprops=dict(marker="o", markersize=3))
        line = ax.axhline if vertical else ax.axvline
        for v, style, text in ((-0.5, "--", "LSL"), (0.5, "--", "USL"), (0.0, ":", "Target")):
            line(v, color=C["spec"] if v else C["target"], ls=style, lw=1.2)
            if vertical:
                ax.annotate(text, (1, v), xycoords=("axes fraction", "data"), xytext=(-3, 3),
                            textcoords="offset points", color=C["spec"] if v else C["target"], fontsize=8, ha="right")
            else:
                ax.annotate(text, (v, 1), xycoords=("data", "axes fraction"), xytext=(3, -12),
                            textcoords="offset points", color=C["spec"] if v else C["target"], fontsize=8)
        if vertical:
            ax.set_xticks(range(1, len(labels) + 1), labels, rotation=30, ha="right")
            ax.set_ylabel("(value - target) / (USL - LSL)")
        else:
            ax.set_yticks(range(1, len(labels) + 1), labels)
            ax.set_xlabel("(value - target) / (USL - LSL)")
    else:
        ax.text(0.5, 0.5, "No variable has both LSL and USL", ha="center", va="center", transform=ax.transAxes)
    _style(ax)
    fig.suptitle("Capability Box Plots (normalized to the spec width; limits at ±0.5)", fontsize=11,
                 weight="bold", x=0.01, ha="left")
    return fig, notes


# ---------------------------------------------------------------------------
# Correlation / chromaticity
# ---------------------------------------------------------------------------

def _pairs(data: pd.DataFrame, x: str, y: str) -> pd.DataFrame:
    """Rows where both columns are numbers, as columns 'x' and 'y' (works when x and y are the same column)."""
    return pd.DataFrame({"x": pd.to_numeric(data[x], errors="coerce"),
                         "y": pd.to_numeric(data[y], errors="coerce")}).dropna()


def correlation_stats(data: pd.DataFrame, x: str, y: str) -> Dict[str, float]:
    d = _pairs(data, x, y)
    if len(d) < 3 or d["x"].nunique() < 2:
        return {"n": len(d)}
    res = stats.linregress(d["x"], d["y"])
    return {"n": len(d), "correlation": float(d["x"].corr(d["y"])), "r_squared": float(res.rvalue ** 2),
            "slope": float(res.slope), "intercept": float(res.intercept), "p_value": float(res.pvalue),
            "std_err": float(res.stderr), "x_mean": float(d["x"].mean()), "x_std": float(d["x"].std()),
            "y_mean": float(d["y"].mean()), "y_std": float(d["y"].std())}


def correlation_figure(data: pd.DataFrame, x: str, y: str, spec: SpecFn, show_spec: bool = True,
                       show_fit: bool = True, show_hist: bool = True) -> Figure:
    d = _pairs(data, x, y)
    fig = _fig(8.5, 7.5)
    if show_hist:
        gs = fig.add_gridspec(2, 2, width_ratios=[4, 1], height_ratios=[1, 4])
        ax = fig.add_subplot(gs[1, 0])
        axx = fig.add_subplot(gs[0, 0], sharex=ax)
        axy = fig.add_subplot(gs[1, 1], sharey=ax)
        axx.hist(d["x"], bins=30, color=C["bar"], edgecolor="white", linewidth=0.4)
        axy.hist(d["y"], bins=30, orientation="horizontal", color=C["bar"], edgecolor="white", linewidth=0.4)
        for a in (axx, axy):
            _style(a)
            a.tick_params(labelbottom=a is axy, labelleft=a is axx)
    else:
        ax = fig.add_subplot()
    ax.scatter(d["x"], d["y"], s=14, color=C["accent"], alpha=0.55, edgecolors="none", label="Data")
    xl, xu, xt = spec(x)
    yl, yu, yt = spec(y)
    if show_spec:
        if None not in (xl, xu, yl, yu):
            ax.add_patch(Rectangle((xl, yl), xu - xl, yu - yl, fill=False, ec=C["spec"], ls="--", lw=1.4,
                                   label="Spec limits"))
        else:
            _spec_lines(ax, xl, xu, None, vertical=True, labels=False)
            _spec_lines(ax, yl, yu, None, vertical=False, labels=False)
        if xt is not None and yt is not None:
            ax.plot([xt], [yt], marker="o", ms=9, color=C["spec"], mec="white", label="Target", ls="none")
    s = correlation_stats(data, x, y)
    if show_fit and "slope" in s:
        xs = np.linspace(d["x"].min(), d["x"].max(), 50)
        ax.plot(xs, s["slope"] * xs + s["intercept"], color=C["text"], lw=1.5,
                label=f"Fit: y = {s['slope']:.4g}x + {s['intercept']:.4g}  (R² = {s['r_squared']:.4f})")
    ax.set_xlabel(x)
    ax.set_ylabel(y)
    ax.legend(fontsize=8, loc="best")
    _style(ax)
    fig.suptitle(f"{x} vs {y}", fontsize=11, weight="bold", x=0.01, ha="left")
    return fig
