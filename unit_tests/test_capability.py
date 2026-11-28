"""Capability indices: one fitted distribution drives every number."""

import numpy as np
import pytest
from scipy import stats

from src.core import capability_engine as ce

RNG = np.random.default_rng(11)


def _shifted_gamma(n=200):
    return 2.0 + RNG.gamma(3.0, 0.15, n)


@pytest.mark.parametrize("key", ["gamma", "weibull", "exponential", "lognormal", "shash", "mixture2", "johnson"])
def test_indices_and_expected_percent_come_from_the_selected_fit(key):
    x = _shifted_gamma()
    f = ce.fit(x, key)
    assert f is not None
    lsl, usl = 2.05, 3.6
    cap = ce.capability(x, f, lsl, usl)
    p_lo, p_mid, p_hi = (float(f.ppf(p)) for p in (ce.P_LO, ce.P_MID, ce.P_HI))
    assert cap.ppu == pytest.approx((usl - p_mid) / (p_hi - p_mid))
    assert cap.ppl == pytest.approx((p_mid - lsl) / (p_mid - p_lo))
    assert cap.expected_outside == pytest.approx(100 * (float(f.cdf(lsl)) + float(f.sf(usl))))


def test_analyze_uses_same_fit_for_selection_and_indices():
    x = _shifted_gamma()
    cap, chosen, fits = ce.analyze(x, lsl=2.05, usl=3.6, distribution="gamma")
    assert chosen is next(f for f in fits if f.key == "gamma")
    again = ce.capability(x, chosen, 2.05, 3.6)
    assert again.ppk == cap.ppk and again.expected_outside == cap.expected_outside


def test_normal_indices_and_negative_ppk():
    x = RNG.normal(10.0, 1.0, 200)
    f = ce.fit_normal(x)
    cap = ce.capability(x, f, lsl=4.0, usl=9.5, target=7.0)
    m, s = x.mean(), x.std(ddof=1)
    assert cap.ppu == pytest.approx((9.5 - m) / (3 * s))
    assert cap.ppk == cap.ppu and cap.ppk < 0
    assert cap.pp == pytest.approx(5.5 / (6 * s))
    assert cap.cpm == pytest.approx(min(3.0, 2.5) / (3 * s * np.sqrt(1 + ((m - 7.0) / s) ** 2)))
    assert cap.expected_above == pytest.approx(100 * stats.norm.sf(9.5, m, s))


def test_moving_range_within_sigma():
    x = np.array([1.0, 3.0, 2.0, 5.0])  # moving ranges 2, 1, 3 -> average 2
    assert ce.moving_range_sigma(x) == pytest.approx(2.0 / 1.1283791670955126)
    assert ce.D2_SPAN2 == pytest.approx(1.128379, abs=1e-6)


def test_within_sigma_depends_on_row_order():
    x = RNG.normal(0, 1, 50)
    assert ce.moving_range_sigma(x) != pytest.approx(ce.moving_range_sigma(np.sort(x)))


def test_normal_cpk_uses_within_sigma():
    x = np.array([10.2, 9.8, 10.5, 10.1, 9.6, 10.4, 10.0, 9.9, 10.3, 9.7])
    f = ce.fit_normal(x)
    cap = ce.capability(x, f, lsl=9.0, usl=11.0)
    sw = np.mean(np.abs(np.diff(x))) / ce.D2_SPAN2
    m = x.mean()
    assert cap.within_sigma == pytest.approx(sw)
    assert cap.cpk == pytest.approx(min(m - 9.0, 11.0 - m) / (3 * sw))
    assert cap.cp == pytest.approx(2.0 / (6 * sw))
    assert cap.expected_within_outside == pytest.approx(100 * (stats.norm.cdf(9.0, m, sw) + stats.norm.sf(11.0, m, sw)))


def test_nonnormal_has_no_within_indices():
    x = RNG.lognormal(0, 0.4, 100)
    cap = ce.capability(x, ce.fit_lognormal(x), lsl=0.3, usl=3.0)
    assert cap.cpk is None and cap.cp is None and cap.within_sigma is None


def test_one_sided_specs():
    x = RNG.lognormal(0, 0.4, 100)
    f = ce.fit_lognormal(x)
    upper = ce.capability(x, f, usl=3.0)
    assert upper.ppl is None and upper.pp is None and upper.ppk == upper.ppu
    lower = ce.capability(x, f, lsl=0.3)
    assert lower.ppu is None and lower.ppk == lower.ppl


def test_observed_percent():
    x = np.array([1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0])
    cap = ce.capability(x, ce.fit_normal(x), lsl=2.5, usl=8.5)
    assert cap.observed_below == pytest.approx(20.0)
    assert cap.observed_above == pytest.approx(20.0)
    assert cap.observed_outside == pytest.approx(40.0)


def test_nonnormal_cpm_uses_fitted_mean_and_sd():
    f = ce.fit_from_params("lognormal", {"mu": 1.0743138, "sigma": 0.9674923})
    cap = ce.capability(np.array([1.0, 2.0]), f, lsl=3, usl=25, target=10)
    d = stats.lognorm(0.9674923, 0, np.exp(1.0743138))
    p_lo, p_mid, p_hi = d.ppf([ce.P_LO, 0.5, ce.P_HI])
    expected = min((10 - 3) / (p_mid - p_lo), (25 - 10) / (p_hi - p_mid)) / np.sqrt(1 + ((d.mean() - 10) / d.std()) ** 2)
    assert cap.cpm == pytest.approx(expected)


def test_custom_distribution_moments():
    d = ce.SHASHDist(0.0, 1.0, 0.0, 1.0)  # gamma=0, delta=1 is the standard normal
    assert d.mean() == pytest.approx(0.0, abs=1e-7)
    assert d.std() == pytest.approx(1.0, rel=1e-6)
    m = ce.NormalMixtureDist([0.5, 0.5], [-1, 1], [1, 1])
    assert m.std() == pytest.approx(np.sqrt(2.0))
    assert float(m.ppf(0.5)) == pytest.approx(0.0, abs=1e-10)
