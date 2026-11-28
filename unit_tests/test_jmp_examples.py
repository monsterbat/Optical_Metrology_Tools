"""Checks against numbers published in the JMP documentation.

The raw example tables ship only with JMP, so these tests start from the
published fitted parameters or -2LogLikelihood values and check that our
formulas turn them into the same indices and AICc values JMP reports.

Sources:
  Process 4 (Process Measurements.jmp):
  https://www.jmp.com/support/help/en/19.1/jmp/example-of-the-process-capability-platform-with-nonnormal-variables.shtml
  Purity (Tablet Measurements.jmp), statistical details of nonnormal indices:
  https://www.jmp.com/support/help/en/19.0/jmp/statistical-details-for-capability-indices-for-nonnormal-distributions.shtml
"""

import math

import numpy as np
import pytest

from src.core import capability_engine as ce

DUMMY = np.array([1.0, 2.0, 3.0])  # indices below depend only on the fitted distribution


def test_process4_lognormal_indices_match_jmp():
    fitted = ce.fit_from_params("lognormal", {"mu": 1.0743138, "sigma": 0.9674923}, n=100)
    cap = ce.capability(DUMMY, fitted, lsl=3, usl=25, target=10)
    assert round(cap.ppk, 3) == -0.026
    assert round(cap.ppl, 3) == -0.026
    assert round(cap.ppu, 3) == 0.438
    assert round(cap.pp, 3) == 0.414
    assert round(cap.cpm, 3) == 0.220
    assert round(cap.expected_below, 4) == 51.0018
    assert round(cap.expected_above, 4) == 1.3325
    assert round(cap.expected_outside, 4) == 52.3343


def test_negative_ppk_is_not_clipped():
    fitted = ce.fit_from_params("lognormal", {"mu": 1.0743138, "sigma": 0.9674923}, n=100)
    cap = ce.capability(DUMMY, fitted, lsl=3, usl=25, target=10)
    assert cap.ppk < 0


# (distribution key, JMP -2LogLikelihood, JMP AICc) from the Process 4 Comparison Details, n = 100
PROCESS4_COMPARISON = [
    ("lognormal", 492.0409, 496.16461),
    ("shash", 492.39731, 500.81837),
    ("gamma", 502.64901, 506.77272),
    ("exponential", 505.44504, 507.48585),
    ("weibull", 504.59022, 508.71393),
    ("johnson", 500.6064, 509.02745),
    ("mixture3", 494.66867, 512.25109),
    ("mixture2", 507.506, 518.1443),
    ("lev", 536.02137, 540.14508),
    ("normal", 599.82521, 603.94892),
    ("sev", 663.82899, 667.9527),
]


@pytest.mark.parametrize("key,m2ll,jmp_aicc", PROCESS4_COMPARISON)
def test_process4_aicc_matches_jmp(key, m2ll, jmp_aicc):
    k = ce.PARAM_COUNT[key]
    assert abs(ce.aicc(-m2ll / 2.0, k, 100) - jmp_aicc) < 1e-4


def test_process4_best_fit_order_matches_jmp():
    ranked = sorted(PROCESS4_COMPARISON, key=lambda r: ce.aicc(-r[1] / 2.0, ce.PARAM_COUNT[r[0]], 100))
    assert [r[0] for r in ranked] == [r[0] for r in PROCESS4_COMPARISON]


def test_normal_minus2loglik_uses_unbiased_sd():
    n, s = 100, 4.880206  # Process 4 sample standard deviation
    jmp = 599.82521
    with_s = n * math.log(2 * math.pi * s * s) + (n - 1)
    sigma_mle = s * math.sqrt((n - 1) / n)
    with_mle = n * math.log(2 * math.pi * sigma_mle ** 2) + n
    assert abs(with_s - jmp) < 1e-4
    assert abs(with_mle - jmp) > 1e-3  # the MLE sigma would not reproduce JMP


def test_fit_normal_loglik_follows_jmp_definition():
    rng = np.random.default_rng(4)
    x = rng.normal(4.6, 4.9, 100)
    f = ce.fit_normal(x)
    s = np.std(x, ddof=1)
    assert f.params["sigma"] == pytest.approx(s, rel=1e-14)
    assert f.minus2loglik == pytest.approx(100 * math.log(2 * math.pi * s * s) + 99, rel=1e-12)


def test_purity_weibull_ppk_matches_jmp():
    fitted = ce.fit_from_params("weibull", {"alpha": 99.918708989, "beta": 1589.7167836})
    cap = ce.capability(DUMMY, fitted, lsl=99.5)
    assert round(cap.ppk, 5) == 1.01099
    assert cap.ppu is None and cap.pp is None


def test_param_counts_match_fitters():
    rng = np.random.default_rng(7)
    x = rng.gamma(4.0, 0.5, 400) + 0.2
    for key in ce.BEST_FIT_ORDER_19:
        f = ce.fit(x if key != "beta" else x / (x.max() + 1), key)
        if f is None:
            continue
        expected = 3 if key == "johnson" and f.params.get("family") == "Sl" else ce.PARAM_COUNT[key]
        assert f.k == expected, key


def test_pickles_acid_normal_within_and_overall_match_jmp():
    """Pickles.jmp Acid: N=24, mean 10.56667, within sigma 1.159801, overall sigma 1.676608.

    https://www.jmp.com/support/help/en/19.1/jmp/example-of-process-capability.shtml
    JMP reports Cpk 0.738, Ppk 0.510, expected % below LSL 1.3448 (within) and 6.2901 (overall);
    those three numbers all imply LSL = 8.
    """
    fitted = ce.fit_from_params("normal", {"mu": 10.56667, "sigma": 1.676608}, n=24)
    cap = ce.capability(DUMMY, fitted, lsl=8, usl=17, within_sigma=1.159801)
    published = {"cpk": 0.738, "cpl": 0.738, "cpu": 1.849, "cp": 1.293,
                 "ppk": 0.510, "ppl": 0.510, "ppu": 1.279, "pp": 0.895}
    for key, value in published.items():
        assert round(getattr(cap, key), 3) == value, key
    assert round(cap.expected_within_below, 4) == 1.3448
    assert round(cap.expected_within_above, 4) == 0.0000
    assert round(cap.expected_below, 4) == 6.2901
    assert round(cap.expected_above, 4) == 0.0062
    assert round(cap.expected_outside, 4) == 6.2963
    assert cap.cpm is None  # no target, no Cpm


def test_semiconductor_pnp1_normal_matches_jmp():
    """Semiconductor Capability.jmp PNP1 (N=1455), individual detail report in the JMP 19.1 help:
    https://www.jmp.com/support/help/en/19.1/jmp/individual-detail-reports.shtml
    """
    fitted = ce.fit_from_params("normal", {"mu": 313.0697, "sigma": 58.35353}, n=1455)
    cap = ce.capability(DUMMY, fitted, lsl=164.39, usl=429.65, target=297.02, within_sigma=59.43013)
    published = {"cpk": 0.654, "cpl": 0.834, "cpu": 0.654, "cp": 0.744, "cpm_within": 0.718,
                 "ppk": 0.666, "ppl": 0.849, "ppu": 0.666, "pp": 0.758, "cpm": 0.730}
    for key, value in published.items():
        assert round(getattr(cap, key), 3) == value, key
    assert round(cap.expected_within_below, 4) == 0.6179
    assert round(cap.expected_within_above, 4) == 2.4902
    assert round(cap.expected_below, 4) == 0.5418
    assert round(cap.expected_above, 4) == 2.2868


def test_process1_lognormal_matches_jmp():
    """Process Measurements.jmp Process 1, Best Fit = Lognormal; limits 3 / 10 / 25."""
    fitted = ce.fit_from_params("lognormal", {"mu": 2.2630009, "sigma": 0.3085345}, n=100)
    cap = ce.capability(DUMMY, fitted, lsl=3, usl=25, target=10)
    published = {"ppk": 1.051, "ppl": 1.139, "ppu": 1.051, "pp": 1.076, "cpm": 1.024}
    for key, value in published.items():
        assert round(getattr(cap, key), 3) == value, key
    assert round(cap.expected_below, 4) == 0.0080
    assert round(cap.expected_above, 4) == 0.0974
    assert abs(ce.aicc(-501.2036 / 2, 2, 100) - 505.32732) < 1e-4
    assert abs(ce.aicc(-512.79284 / 2, 2, 100) - 516.91655) < 1e-4


def test_purity_expected_outside_matches_jmp():
    fitted = ce.fit_from_params("weibull", {"alpha": 99.918708989, "beta": 1589.7167836})
    cap = ce.capability(DUMMY, fitted, lsl=99.5)
    assert round(cap.expected_outside, 5) == 0.12604
