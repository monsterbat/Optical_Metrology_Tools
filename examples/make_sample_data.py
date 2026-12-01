"""Write a made-up display measurement file and its spec limits, for trying the tool.

Every number is generated from a fixed random seed; nothing comes from a real
production line. All values are in arbitrary units on a round scale (most targets
are 100 with limits 80 to 120), so they cannot be read as a real product spec. Usage:

    python examples/make_sample_data.py            # writes into examples/
    python examples/make_sample_data.py OUT_DIR

Outputs (CSV files are git-ignored, so they stay on your computer):
    sample_measurements.csv   one row per test, with a few retested panels and one bad reading
    sample_spec_limits.csv    LSL / Target / USL for each measured variable
"""

import os
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from src.core.data_processor import PythonPCCore  # noqa: E402

VARIABLES = ["Center_Luminance", "Uniformity", "Contrast_Ratio", "White_x", "White_y", "Response_Time"]

SPEC_LIMITS = pd.DataFrame({
    "Variable": VARIABLES,
    "LSL": [80, 80, 80, 80, 80, None],
    "Target": [100, None, 100, 100, 100, None],
    "USL": [120, None, 120, 120, 120, 120],
})


def make_samples(panels: int = 300, retests: int = 18, seed: int = 2) -> pd.DataFrame:
    """Measurements for `panels` panels; `retests` of them failed once and were tested again."""
    rng = np.random.default_rng(seed)
    core = PythonPCCore()  # the duplicate rule looks for its serial, result and time columns
    serials = [f"DEMO{i:05d}" for i in range(panels)]
    retested = rng.choice(panels, retests, replace=False)
    rows = []
    minute = 0
    for i, sn in enumerate(serials):
        if i in retested:  # first try fails, the retest a few minutes later passes
            rows.append((sn, "FAIL", minute))
            rows.append((sn, "PASS", minute + 7))
        else:
            rows.append((sn, "PASS", minute))
        minute += 2
    df = pd.DataFrame(rows, columns=[core.sn_col_name, core.judge_col_name, "minute"])
    start = pd.Timestamp("2026-01-05 08:00")
    df[core.date_col_name] = (start + pd.to_timedelta(df.pop("minute"), "min")).dt.strftime("%Y%m%d-%H%M%S")
    n = len(df)
    df["Center_Luminance"] = rng.lognormal(np.log(100), 0.035, n)
    df["Uniformity"] = 99 - rng.gamma(2.0, 2.0, n)
    df["Contrast_Ratio"] = rng.normal(100, 3.8, n)
    df["White_x"] = rng.normal(100, 3.2, n)
    df["White_y"] = 100 + 0.7 * (df["White_x"] - 100) + rng.normal(0, 1.6, n)
    df["Response_Time"] = 50 + rng.weibull(1.8, n) * 22
    failed = df[core.judge_col_name] == "FAIL"  # failed tries read a little low
    df.loc[failed, "Center_Luminance"] *= 0.93
    df.loc[df.index[40], "Contrast_Ratio"] = 4.0  # one broken reading, for the outlier step
    return df.round(2)


def main(out_dir: str) -> None:
    os.makedirs(out_dir, exist_ok=True)
    data_path = os.path.join(out_dir, "sample_measurements.csv")
    limits_path = os.path.join(out_dir, "sample_spec_limits.csv")
    make_samples().to_csv(data_path, index=False)
    SPEC_LIMITS.to_csv(limits_path, index=False)
    print(f"wrote {data_path}")
    print(f"wrote {limits_path}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.abspath(__file__)))
