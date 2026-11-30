"""Properties the capability engine must have, checked without JMP.

- Changing units (scale, and shift for location-scale families) moves the data and
  the spec limits together, so every capability index must stay the same.
- The stored log-likelihood, AICc and expected percentages must match a direct
  recomputation from the fitted distribution.
- Maximum-likelihood fits must be at least as good as an independent optimiser
  (scipy for the standard families, scikit-learn for the normal mixtures).
- Ppk ignores the row order; the within sigma behind Cpk follows it.
- The old calculator and the new report model give the same numbers.
- The AAB duplicate rule keeps the first PASS among the first three tests,
  as scripts/jsl/duplicate_process.jsl does.
"""

import contextlib
import io
import math

import numpy as np
import pandas as pd
import pytest
from scipy import stats

from src.core import capability_engine as ce
from src.core.data_processor import PythonPCCore
from src.core.pc_calculator import ProcessCapabilityCalculator

N = 240
_rng = np.random.default_rng(20261130)
SAMPLES = {
    "normal": _rng.normal(50, 2, N),
    "lognormal": _rng.lognormal(np.log(20), 0.25, N),
    "gamma": _rng.gamma(4.0, 3.0, N),
    "weibull": 10 * _rng.weibull(2.2, N),
    "exponential": _rng.exponential(5.0, N),
    "sev": stats.gumbel_l(30, 1.5).rvs(N, random_state=1),
    "lev": stats.gumbel_r(30, 1.5).rvs(N, random_state=2),
    "beta": _rng.beta(3, 6, N),
    "shash": ce.SHASHDist(10, 2, 0.4, 1.3).ppf(_rng.uniform(size=N)),
    "mixture2": np.r_[_rng.normal(10, 1, 140), _rng.normal(15, 1.2, 100)],
    "mixture3": np.r_[_rng.normal(10, 0.8, 80), _rng.normal(14, 0.8, 80), _rng.normal(18, 1, 80)],
    "johnson": stats.johnsonsu(0.8, 1.6, 20, 3).rvs(N, random_state=3),
}
LOCATION_SCALE = ["normal", "sev", "lev", "shash", "mixture2", "mixture3", "johnson"]
SCALE_ONLY = ["lognormal", "gamma", "weibull", "exponential"]
INDICES = ("ppk", "ppl", "ppu", "pp", "cpm")


def specs(x):
    lo, hi = np.percentile(x, [0.5, 99.5])
    w = hi - lo
    return lo - 0.1 * w, hi + 0.15 * w, float(np.median(x))


def capability(x, key, lsl, usl, target):
    fitted = ce.fit(x, key)
    assert fitted is not None, key
    return fitted, ce.capability(x, fitted, lsl, usl, target)


@pytest.mark.parametrize("key", LOCATION_SCALE + SCALE_ONLY)
def test_indices_do_not_depend_on_units(key):
    x = SAMPLES[key]
    lsl, usl, target = specs(x)
    a, b = (2.5, 100.0) if key in LOCATION_SCALE else (3.7, 0.0)
    f1, c1 = capability(x, key, lsl, usl, target)
    f2, c2 = capability(a * x + b, key, a * lsl + b, a * usl + b, a * target + b)
    for name in INDICES:
        assert getattr(c2, name) == pytest.approx(getattr(c1, name), rel=1e-4), name
    assert c2.expected_outside == pytest.approx(c1.expected_outside, abs=1e-4)
    assert f2.loglik + N * math.log(a) == pytest.approx(f1.loglik, abs=1e-3)  # density Jacobian


@pytest.mark.parametrize("key, lims", [("normal", None), ("beta", (0.05, 0.75, 0.33))])
def test_mirror_swaps_lower_and_upper(key, lims):
    x = SAMPLES[key]
    lsl, usl, target = lims or specs(x)
    centre = 1.0 if key == "beta" else 0.0  # beta mirrors inside (0, 1)
    sign = -1.0
    _, c1 = capability(x, key, lsl, usl, target)
    _, c2 = capability(centre + sign * x, key, centre + sign * usl, centre + sign * lsl, centre + sign * target)
    assert c2.ppu == pytest.approx(c1.ppl, rel=1e-4) and c2.ppl == pytest.approx(c1.ppu, rel=1e-4)


@pytest.mark.parametrize("key", list(SAMPLES))
def test_loglik_aicc_and_expected_recompute(key):
    x = SAMPLES[key]
    f = ce.fit(x, key)
    ll = float(np.sum(f.dist.logpdf(x)))
    k, n = f.k, len(x)
    assert ll == pytest.approx(f.loglik, abs=1e-8)
    assert f.aicc == pytest.approx(-2 * ll + 2 * k + 2 * k * (k + 1) / (n - k - 1), abs=1e-8)
    assert k == ce.PARAM_COUNT[key]
    lsl, usl, target = specs(x)
    if key == "beta":
        lsl, usl, target = 0.05, 0.75, 0.33
    c = ce.capability(x, f, lsl, usl, target)
    assert c.expected_below == pytest.approx(100 * float(f.dist.cdf(lsl)), abs=1e-9)
    assert c.expected_above == pytest.approx(100 * float(1 - f.dist.cdf(usl)), abs=1e-9)


SCIPY_MLE = {"lognormal": (stats.lognorm, dict(floc=0)), "gamma": (stats.gamma, dict(floc=0)),
             "weibull": (stats.weibull_min, dict(floc=0)), "exponential": (stats.expon, dict(floc=0)),
             "sev": (stats.gumbel_l, {}), "lev": (stats.gumbel_r, {}), "beta": (stats.beta, dict(floc=0, fscale=1))}


@pytest.mark.parametrize("key", list(SCIPY_MLE))
def test_mle_at_least_as_good_as_scipy(key):
    dist, kw = SCIPY_MLE[key]
    x = SAMPLES[key]
    params = dist.fit(x, **kw)
    assert ce.fit(x, key).loglik >= float(np.sum(dist.logpdf(x, *params))) - 1e-4


@pytest.mark.parametrize("key, m", [("mixture2", 2), ("mixture3", 3)])
def test_mixture_at_least_as_good_as_sklearn(key, m):
    mixture = pytest.importorskip("sklearn.mixture")
    x = SAMPLES[key].reshape(-1, 1)
    gm = mixture.GaussianMixture(m, n_init=10, random_state=0, tol=1e-10, max_iter=5000, reg_covar=0).fit(x)
    assert ce.fit(SAMPLES[key], key).loglik >= gm.score(x) * len(x) - 1e-3


def test_row_order_changes_cpk_not_ppk():
    x = SAMPLES["normal"]
    lsl, usl, target = specs(x)
    _, c1 = capability(x, "normal", lsl, usl, target)
    _, c2 = capability(np.random.default_rng(7).permutation(x), "normal", lsl, usl, target)
    assert c2.ppk == pytest.approx(c1.ppk, rel=1e-12)
    assert c2.cpk != pytest.approx(c1.cpk, rel=1e-6)
    assert c1.within_sigma == pytest.approx(np.mean(np.abs(np.diff(x))) / (2 / math.sqrt(math.pi)))


def test_old_calculator_matches_report_model():
    from src.qt.report_model import ReportModel
    cols = ["normal", "lognormal", "gamma", "lev"]
    df = pd.DataFrame({k: SAMPLES[k] for k in cols})
    lim = pd.DataFrame([dict(zip(("Variable", "LSL", "USL", "Target"), (k,) + specs(SAMPLES[k]))) for k in cols])
    with contextlib.redirect_stdout(io.StringIO()):
        old = ProcessCapabilityCalculator(19).calculate_process_capability(df, cols, lim)
    new = ReportModel(df, lim, cols)
    for k in cols:
        assert old[k]["best_distribution"] == new.variables[k].fit.name
        for field in INDICES + ("cpk", "expected_outside"):
            mine = getattr(new.variables[k].capability, field)
            assert (old[k][field] is None and mine is None) or old[k][field] == pytest.approx(mine, rel=1e-12), field


# --- AAB duplicate rule ---------------------------------------------------------

_CORE = PythonPCCore()
SN, JUDGE, TIME = _CORE.sn_col_name, _CORE.judge_col_name, _CORE.date_col_name


def run_aab(df):
    core = PythonPCCore()
    core.save_excluded_files = False
    core.processed_data = df
    with contextlib.redirect_stdout(io.StringIO()):
        ok, _ = core.exclude_duplicates()
    assert ok
    return core.processed_data


def kept_after_aab(results, times=None):
    times = times or [f"20260301-08{i:02d}00" for i in range(len(results))]
    df = pd.DataFrame({SN: ["A"] * len(results), JUDGE: results, TIME: times, "v": np.arange(len(results))})
    return list(run_aab(df)["v"])


@pytest.mark.parametrize("results, kept", [
    (["PASS"], [0]), (["FAIL"], [0]),
    (["PASS", "PASS"], [0]), (["FAIL", "PASS"], [1]), (["PASS", "FAIL"], [0]), (["FAIL", "FAIL"], [1]),
    (["PASS", "PASS", "PASS"], [0]), (["PASS", "PASS", "FAIL"], [0]), (["PASS", "FAIL", "FAIL"], [0]),
    (["FAIL", "PASS", "FAIL"], [1]), (["FAIL", "PASS", "PASS"], [1]), (["FAIL", "FAIL", "PASS"], [2]),
    (["FAIL", "FAIL", "FAIL"], [2]),
    (["FAIL", "FAIL", "FAIL", "PASS"], [2]), (["FAIL", "PASS", "PASS", "PASS", "PASS"], [1]),
])
def test_aab_keeps_first_pass_of_first_three(results, kept):
    assert kept_after_aab(results) == kept


def test_aab_uses_test_time_not_file_order():
    # by test time the order is PASS (08:00), FAIL (09:00), PASS (10:00): the 08:00 row is the first PASS
    assert kept_after_aab(["FAIL", "PASS", "PASS"], ["20260301-090000", "20260301-100000", "20260301-080000"]) == [2]


def jsl_reference(df):
    """Line-by-line transcription of the Done/Unclear/Excluded marking in scripts/jsl/duplicate_process.jsl."""
    d = df.sort_values([SN, TIME], kind="stable")
    kept = []
    for _, g in d.groupby(SN, sort=False):
        status = []
        for i, judge in enumerate(g[JUDGE]):
            p = judge == "PASS"
            if i == 0:
                status.append("Done" if p else "Unclear")
            elif i >= 3 or status[i - 1] in ("Done", "Excluded"):
                status.append("Excluded")
            else:  # previous one Unclear
                status[i - 1] = "Excluded"
                status.append("Done" if p else "Unclear")
        kept += [v for v, s in zip(g["v"], status) if s != "Excluded"]
    return sorted(kept)


def test_aab_matches_jsl_on_random_retests():
    rng = np.random.default_rng(11)
    serials = rng.integers(0, 1500, 5000)
    seconds = rng.permutation(5000) * 7  # distinct test times, file order unrelated to time
    df = pd.DataFrame({SN: [f"S{s:04d}" for s in serials],
                       JUDGE: rng.choice(["PASS", "FAIL"], 5000, p=[0.6, 0.4]),
                       TIME: (pd.Timestamp("2026-03-01") + pd.to_timedelta(seconds, "s")).strftime("%Y%m%d-%H%M%S"),
                       "v": np.arange(5000)})
    out = run_aab(df)
    assert sorted(out["v"]) == jsl_reference(df)
    assert out[SN].is_unique
    first_seen = list(dict.fromkeys(df[SN]))
    assert list(out[SN]) == first_seen  # output follows the first appearance of each serial number


def test_aab_keeps_rows_without_serial_and_unreadable_times_go_last():
    df = pd.DataFrame({SN: ["A", None, "A", None, "A"], JUDGE: ["FAIL", "FAIL", "PASS", "PASS", "PASS"],
                       TIME: ["20260301-090000", "x", "garbled", "", "20260301-100000"], "v": range(5)})
    # A by time: FAIL 09:00, PASS 10:00, then the unreadable PASS -> keeps the 10:00 PASS
    assert sorted(run_aab(df)["v"]) == [1, 3, 4]


def test_parse_test_times():
    got = PythonPCCore._parse_test_times(pd.Series(["20250118-174934", " 20250118-174934.5 ", "20251318-000000",
                                                    "2025-01-18 17:49:34", "nan", None, 20250118174934]))
    assert list(got[:2]) == [pd.Timestamp(2025, 1, 18, 17, 49, 34)] * 2
    assert got[2:].isna().all()


def test_aab_speed():
    import time
    rng = np.random.default_rng(3)
    n = 20000
    df = pd.DataFrame({SN: [f"S{s:05d}" for s in rng.integers(0, 8000, n)],
                       JUDGE: rng.choice(["PASS", "FAIL"], n),
                       TIME: [f"20260301-{h:02d}{m:02d}{s:02d}" for h, m, s in rng.integers(0, [24, 60, 60], (n, 3))],
                       "v": np.arange(n)})
    start = time.perf_counter()
    run_aab(df)
    assert time.perf_counter() - start < 2.0
