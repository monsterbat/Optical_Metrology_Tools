"""Rebuild the README screenshots in assets/readme/ from the made-up sample data.

Runs the real windows on Qt's offscreen platform, walks through the same steps as
the README and saves one PNG per step. Usage:

    python examples/readme_screenshots.py
"""

import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "examples"))

from PySide6.QtWidgets import QApplication  # noqa: E402

import make_sample_data  # noqa: E402
from src.qt.main_window import MainWindow, OutlierDialog  # noqa: E402
from src.qt.theme import apply_theme  # noqa: E402

OUT = os.path.join(ROOT, "assets", "readme")


def shot(app, widget, name, size=None):
    if size:
        widget.resize(*size)
    widget.show()
    for _ in range(3):
        app.processEvents()
    path = os.path.join(OUT, name)
    widget.grab().save(path)
    print("saved", os.path.relpath(path, ROOT))
    return path


def main():
    os.makedirs(OUT, exist_ok=True)
    work = tempfile.mkdtemp(prefix="omt_readme_")
    make_sample_data.main(work)
    data = os.path.join(work, "sample_measurements.csv")
    limits = os.path.join(work, "sample_spec_limits.csv")

    app = QApplication.instance() or QApplication([])
    w = MainWindow(apply_theme(app, dark=False))
    w.resize(1280, 760)
    w.show()

    w.open_path(data)
    w.select_column("Center_Luminance")
    shot(app, w, "01_open_data.png")

    w.remove_duplicates()
    w.tabs.setCurrentWidget(w.excluded_tab)
    shot(app, w, "02_remove_duplicates.png")

    dlg = OutlierDialog(w, w.model, w.colors)
    shot(app, dlg, "03_exclude_outliers.png", (720, 420))
    w.apply_outliers(dlg.tail.value(), dlg.q.value())
    dlg.close()

    w.load_limits_path(limits)
    w.tabs.setCurrentWidget(w.spec_tab)
    shot(app, w, "04_spec_limits.png")

    report = w.run_capability(background=False)
    shot(app, report, "05_report_summary.png", (1280, 860))
    report._on_outline_clicked(report.outline_items["Center_Luminance"], 0)
    shot(app, report, "06_report_detail.png")

    box = w.open_box_plot()
    shot(app, box, "07_box_plot.png", (1180, 760))
    corr = w.open_correlation()
    shot(app, corr, "08_correlation.png", (1180, 760))

    for win in w.report_windows + w.plot_windows:
        win.close()
    w.close()


if __name__ == "__main__":
    main()
