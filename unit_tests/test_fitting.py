"""Distribution fitting: availability rules, maximum likelihood, parameter recovery."""

import math

import numpy as np
import pytest
from scipy import stats

from src.core import capability_engine as ce

RNG = np.random.default_rng(20261127)

# key -> (sampler, true parameters)
SAMPLES = {
    "normal": (lambda n: RNG.normal(10.0, 2.0, n), {"mu": 10.0, "sigma": 2.0}),
    "lognormal": (lambda n: RNG.lognormal(0.5, 0.4, n), {"mu": 0.5, "sigma": 0.4}),
    "gamma": (lambda n: RNG.gamma(3.0, 1.5, n), {"alpha": 3.0, "sigma": 1.5}),
    "weibull": (lambda n: 2.5 * RNG.weibull(1.8, n), {"alpha": 2.5, "beta": 1.8}),
    "exponential": (lambda n: RNG.exponential(3.0, n), {"sigma": 3.0}),
    "beta": (lambda n: RNG.beta(2.0, 5.0, n), {"alpha": 2.0, "beta": 5.0}),
    "lev": (lambda n: stats.gumbel_r.rvs(5.0, 1.2, size=n, random_state=RNG), {"mu": 5.0, "sigma": 1.2}),
    "sev": (lambda n: stats.gumbel_l.rvs(5.0, 1.2, size=n, random_state=RNG), {"mu": 5.0, "sigma": 1.2}),
}


@pytest.mark.parametrize("key", list(SAMPLES))
def test_parameter_recovery(key):
    sampler, truth = SAMPLES[key]
    f = ce.fit(sampler(20000), key)
    assert f is not None
    for name, value in truth.items():
        assert f.params[name] == pytest.approx(value, rel=0.05), (key, name, f.params)


def test_shash_recovery():
    d = ce.SHASHDist(theta=2.0, sigma=1.5, gamma=0.6, delta=1.4)
    x = d.ppf(RNG.uniform(size=20000))
    f = ce.fit_shash(x)
    for name, value in {"theta": 2.0, "sigma": 1.5, "gamma": 0.6, "delta": 1.4}.items():
        assert f.params[name] == pytest.approx(value, rel=0.1, abs=0.05), (name, f.params)


def test_mixture2_recovery():
    x = np.concatenate([RNG.normal(0.0, 1.0, 6000), RNG.normal(6.0, 0.7, 4000)])
    f = ce.fit_mixture2(x)
    p = f.params
    assert p["mu1"] == pytest.approx(0.0, abs=0.05)
    assert p["mu2"] == pytest.approx(6.0, abs=0.05)
    assert p["sigma1"] == pytest.approx(1.0, rel=0.05)
    assert p["sigma2"] == pytest.approx(0.7, rel=0.05)
    assert p["pi1"] == pytest.approx(0.6, abs=0.02)


def test_mixture3_recovery():
    x = np.concatenate([RNG.normal(-5, 0.6, 3000), RNG.normal(0, 0.6, 4000), RNG.normal(5, 0.6, 3000)])
    p = ce.fit_mixture3(x).params
    assert [round(p[f"mu{i}"]) for i in (1, 2, 3)] == [-5, 0, 5]


@pytest.mark.parametrize("family,params", [
    ("Su", dict(gamma=-0.8, delta=1.6, theta=3.0, sigma=2.0)),
    ("Sb", dict(gamma=0.5, delta=1.2, theta=1.0, sigma=8.0)),
    ("Sl", dict(gamma=-1.0, delta=2.0, theta=1.0, sigma=1.0)),
])
def test_johnson_family_and_shape(family, params):
    d = ce.JohnsonDist(family, **params)
    x = d.ppf(np.random.default_rng(99).uniform(size=20000))
    f = ce.fit_johnson(x)
    assert f is not None
    # A sampled lognormal-type set is never exactly on the Sl boundary, so Su is acceptable there.
    assert f.params["family"] == family or (family == "Sl" and f.params["family"] == "Su")
    for p in (0.05, 0.5, 0.95):
        assert float(f.ppf(p)) == pytest.approx(float(d.ppf(p)), rel=0.03, abs=0.03)
    true_ll = float(np.sum(d.logpdf(x)))
    assert f.loglik == pytest.approx(true_ll, rel=0.002)


def test_johnson_percentile_formulas_are_exact():
    """Fed the exact Slifker-Shapiro quantiles, the estimates return the true parameters."""
    from scipy import special
    z = ce.JOHNSON_Z
    for family, params in [("Su", dict(gamma=-0.8, delta=1.6, theta=3.0, sigma=2.0)),
                           ("Sb", dict(gamma=0.5, delta=1.2, theta=1.0, sigma=8.0)),
                           ("Sl", dict(gamma=-1.0, delta=2.0, theta=1.0, sigma=1.0))]:
        d = ce.JohnsonDist(family, **params)
        q = d.ppf(special.ndtr(np.array([-3 * z, -z, z, 3 * z])))
        est = ce._johnson_from_quantiles(q, quantiles=q)
        assert est[0] == family
        assert np.allclose(est[1:], [params["gamma"], params["delta"], params["theta"], params["sigma"]], atol=1e-9)


def _perturbed_loglik_never_higher(f, key, x):
    base = f.loglik
    for name, value in f.params.items():
        if not isinstance(value, float):
            continue
        for step in (1e-5, -1e-5):
            p = dict(f.params)
            p[name] = value * (1 + step) if value != 0 else step
            if key.startswith("mixture"):
                m = 2 if key == "mixture2" else 3
                tot = sum(p[f"pi{i}"] for i in range(1, m + 1))
                for i in range(1, m + 1):
                    p[f"pi{i}"] /= tot
            ll = float(np.sum(ce.fit_from_params(key, p).dist.logpdf(x)))
            assert ll <= base + 1e-7 * abs(base), (key, name, step, ll - base)


@pytest.mark.parametrize("key", ["lognormal", "gamma", "weibull", "exponential", "beta",
                                 "lev", "sev", "shash", "mixture2", "mixture3"])
def test_fit_is_maximum_likelihood(key):
    base = RNG.gamma(3.0, 0.5, 300) + 0.3
    x = base / (base.max() * 1.05) if key == "beta" else base
    f = ce.fit(x, key)
    assert f is not None
    _perturbed_loglik_never_higher(f, key, x)


@pytest.mark.parametrize("key,scipy_dist,fit_kw", [
    ("gamma", stats.gamma, {"floc": 0}),
    ("weibull", stats.weibull_min, {"floc": 0}),
    ("lev", stats.gumbel_r, {}),
    ("sev", stats.gumbel_l, {}),
])
def test_at_least_as_good_as_scipy(key, scipy_dist, fit_kw):
    x = RNG.gamma(5.0, 0.4, 250) + 0.1
    ours = ce.fit(x, key)
    theirs = float(np.sum(scipy_dist.logpdf(x, *scipy_dist.fit(x, **fit_kw))))
    assert ours.loglik >= theirs - 1e-8 * abs(theirs)


def test_normal_uses_unbiased_sd_and_lognormal_uses_mle():
    x = RNG.lognormal(0.0, 0.3, 50)
    assert ce.fit_normal(x).params["sigma"] == pytest.approx(np.std(x, ddof=1))
    assert ce.fit_lognormal(x).params["sigma"] == pytest.approx(np.std(np.log(x), ddof=0))


def test_availability_rules_follow_jmp():
    with_zero = np.array([0.0, 1.0, 2.0, 3.5, 4.0, 2.2, 1.1, 0.7, 3.3, 2.9])
    assert ce.fit_lognormal(with_zero) is None
    assert ce.fit_gamma(with_zero) is None
    assert ce.fit_weibull(with_zero) is None
    assert ce.fit_exponential(with_zero) is not None  # JMP: nonnegative is enough
    negative = with_zero - 1.0
    assert ce.fit_exponential(negative) is None
    assert ce.fit_beta(with_zero / 5.0) is None  # contains 0
    assert ce.fit_beta(np.clip(with_zero / 5.0, 0.01, 0.99)) is not None


def test_best_fit_candidates_by_version():
    x = RNG.normal(10, 1, 200)
    keys19 = {f.key for f in ce.best_fit(x, jmp_version=19)}
    keys18 = {f.key for f in ce.best_fit(x, jmp_version=18)}
    assert {"sev", "lev"} <= keys19
    assert not ({"sev", "lev"} & keys18)


def test_best_fit_sorted_by_aicc():
    fits = ce.best_fit(RNG.lognormal(1.0, 0.5, 300))
    values = [f.aicc for f in fits]
    assert values == sorted(values)
    assert fits[0].key in ("lognormal", "johnson", "shash")


def test_fit_results_round_trip_through_published_parameters():
    x = RNG.gamma(2.0, 2.0, 500)
    for f in ce.best_fit(x):
        g = ce.fit_from_params(f.key, f.params)
        xs = np.quantile(x, [0.1, 0.5, 0.9])
        assert np.allclose(g.cdf(xs), f.cdf(xs), atol=1e-9), f.key
        assert math.isclose(float(g.ppf(0.99865)), float(f.ppf(0.99865)), rel_tol=1e-6), f.key
