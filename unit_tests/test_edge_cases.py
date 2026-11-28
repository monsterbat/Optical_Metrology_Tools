"""Awkward data must not crash the analysis or produce silent nonsense."""

import numpy as np
import pandas as pd
import pytest

from src.core import capability_engine as ce
from src.ui.pc_preview_dialog import PCPreviewDialog

RNG = np.random.default_rng(8)


class Core:
    def __init__(self, df):
        self.processed_data = df
        self.file_name, self.file_path = "edge.csv", None

    def get_analysis_variables(self):
        return list(self.processed_data.columns)


CASES = {
    "with_zeros": np.r_[np.zeros(5), RNG.gamma(2.0, 1.0, 95)],
    "negative": RNG.normal(-5.0, 2.0, 100),
    "tiny_n": np.array([1.0, 1.2, 0.9, 1.1]),
    "ties": np.round(RNG.normal(3.0, 0.2, 150), 1),
    "large_scale": RNG.lognormal(10.0, 0.3, 200),
    "small_scale": RNG.normal(1e-6, 1e-8, 200),
    "in_unit_interval": RNG.beta(3.0, 4.0, 120),
}


@pytest.mark.parametrize("name", list(CASES))
def test_best_fit_and_capability_survive(name):
    x = CASES[name]
    fits = ce.best_fit(x)
    assert fits, name
    assert all(np.isfinite(f.aicc) for f in fits)
    lo, hi = np.quantile(x, [0.01, 0.99])
    for f in fits:
        cap = ce.capability(x, f, lsl=lo, usl=hi)
        assert cap.ppk is not None and np.isfinite(cap.ppk), (name, f.key)
        assert 0.0 <= cap.expected_outside <= 100.0


def test_positive_only_distributions_skip_zeros_and_negatives():
    keys = {f.key for f in ce.best_fit(CASES["with_zeros"])}
    assert not keys & {"lognormal", "gamma", "weibull"} and "exponential" in keys
    keys = {f.key for f in ce.best_fit(CASES["negative"])}
    assert not keys & {"lognormal", "gamma", "weibull", "exponential", "beta"}


def test_constant_column_is_skipped_not_crashing():
    assert ce.best_fit(np.full(20, 3.3)) == []
    df = pd.DataFrame({"flat": np.full(20, 3.3), "ok": RNG.normal(0, 1, 20)})
    d = PCPreviewDialog(None, Core(df), None)
    d._calculate_initial_results()
    assert list(d.pc_results) == ["ok"]


def test_missing_values_keep_order_for_moving_range():
    x = pd.Series([1.0, np.nan, 3.0, 2.0, np.nan, 5.0])
    assert ce.moving_range_sigma(x) == pytest.approx(np.mean([2.0, 1.0, 3.0]) / ce.D2_SPAN2)


def test_no_spec_limits_gives_no_indices():
    x = RNG.normal(0, 1, 50)
    cap = ce.capability(x, ce.fit_normal(x))
    assert cap.ppk is None and cap.pp is None and cap.expected_outside == 0.0


def test_unavailable_distribution_request_raises():
    with pytest.raises(ValueError):
        ce.analyze(CASES["negative"], lsl=-9, usl=0, distribution="lognormal")
