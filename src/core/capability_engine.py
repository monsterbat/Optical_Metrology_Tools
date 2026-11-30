"""JMP-aligned process capability engine.

Reproduces the distribution fitting, Best Fit selection and capability indices
of JMP's Process Capability platform, following the formulas published in the
JMP documentation (JMP 18-19):

* Continuous fit distributions, AICc and parameterizations
  https://www.jmp.com/support/help/en/19.1/jmp/statistical-details-for-continuous-distributions.shtml
  https://www.jmp.com/support/help/en/19.1/jmp/statistical-details-for-the-parameterizations-of-distributions.shtml
* Best Fit candidates of the Process Capability platform
  https://www.jmp.com/support/help/en/19.1/jmp/distribution-options.shtml
* Capability indices for non-normal distributions (percentile method)
  https://www.jmp.com/support/help/en/19.0/jmp/statistical-details-for-capability-indices-for-nonnormal-distributions.shtml
* Within / overall sigma
  https://www.jmp.com/support/help/en/19.1/jmp/statistical-details-for-variation-statistics.shtml

Rules that decide whether the numbers match JMP:

* No threshold parameters. Gamma, Lognormal and Weibull need x > 0,
  Exponential x >= 0, Beta 0 < x < 1.
* Normal uses the unbiased standard deviation (n - 1), also inside -2LogLikelihood.
* Every other distribution except Johnson is fitted by maximum likelihood.
* Best Fit = smallest AICc = -2 logL + 2k + 2k(k+1)/(n-k-1).
* Non-normal indices use the percentile method (0.135 %, 50 %, 99.865 %).
* Within-sigma indices (Cp, Cpk) exist only for the normal distribution.
  Without subgroups, within sigma = average moving range / d2(2), rows in
  their original order.
* Indices are never clipped: a process centred outside the limits has a
  negative Ppk.

Johnson and the normal mixtures are marked ``approximate``: JMP does not
publish its Johnson quantile-matching settings or its mixture initialisation,
so those fits can land on slightly different parameters than JMP's.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Sequence

import numpy as np
from scipy import integrate, optimize, special, stats

P_LO, P_MID, P_HI = 0.00135, 0.5, 0.99865
D2_SPAN2 = 2.0 / math.sqrt(math.pi)  # d2 for moving ranges of span 2 = 1.128379...
_LOG_SQRT_2PI = 0.5 * math.log(2.0 * math.pi)

# Process Capability "Best Fit" candidates, in the order JMP lists them.
BEST_FIT_ORDER_19 = [
    "normal", "beta", "exponential", "gamma", "johnson", "lev", "lognormal",
    "mixture2", "mixture3", "shash", "sev", "weibull",
]
# SEV and LEV were added to the Process Capability Best Fit list in JMP 19.
BEST_FIT_ORDER_18 = [k for k in BEST_FIT_ORDER_19 if k not in ("sev", "lev")]


def aicc(loglik: float, k: int, n: int) -> float:
    """AICc exactly as JMP defines it; inf when n is too small for k."""
    if not np.isfinite(loglik) or n - k - 1 <= 0:
        return math.inf
    return -2.0 * loglik + 2.0 * k + 2.0 * k * (k + 1) / (n - k - 1)


# ---------------------------------------------------------------------------
# Distribution objects with a common interface: pdf, logpdf, cdf, sf, ppf,
# mean, std. scipy frozen distributions already expose it; the custom ones
# below implement the same methods.
# ---------------------------------------------------------------------------

def _log_cosh(w):
    a = np.abs(w)
    return a + np.log1p(np.exp(-2.0 * a)) - math.log(2.0)


class _QuantileMoments:
    """Mean and standard deviation from E[X^k] = integral of Q(p)^k dp."""

    def _moments(self):
        if getattr(self, "_mom", None) is None:
            q = lambda p: float(self.ppf(p))
            m1 = integrate.quad(q, 0.0, 1.0, limit=400)[0]
            m2 = integrate.quad(lambda p: q(p) ** 2, 0.0, 1.0, limit=400)[0]
            self._mom = (m1, math.sqrt(max(m2 - m1 * m1, 0.0)))
        return self._mom

    def mean(self):
        return self._moments()[0]

    def std(self):
        return self._moments()[1]

    def pdf(self, x):
        return np.exp(self.logpdf(x))

    def sf(self, x):
        return 1.0 - self.cdf(x)


class SHASHDist(_QuantileMoments):
    """JMP SHASH: w = gamma + delta*asinh((x-theta)/sigma), sinh(w) ~ N(0,1)."""

    def __init__(self, theta, sigma, gamma, delta):
        self.theta, self.sigma, self.gamma, self.delta = theta, sigma, gamma, delta

    def _w(self, x):
        z = (np.asarray(x, float) - self.theta) / self.sigma
        return self.gamma + self.delta * np.arcsinh(z), z

    def logpdf(self, x):
        w, z = self._w(x)
        return (math.log(self.delta) + _log_cosh(w) - math.log(self.sigma)
                - 0.5 * np.log1p(z * z) - _LOG_SQRT_2PI - 0.5 * np.sinh(w) ** 2)

    def cdf(self, x):
        w, _ = self._w(x)
        return special.ndtr(np.sinh(w))

    def ppf(self, p):
        u = np.arcsinh(special.ndtri(np.asarray(p, float)))
        return self.theta + self.sigma * np.sinh((u - self.gamma) / self.delta)


class NormalMixtureDist:
    """Mixture of normals with weights pi_i, means mu_i, sds sigma_i."""

    def __init__(self, weights, means, sds):
        self.w = np.asarray(weights, float)
        self.mu = np.asarray(means, float)
        self.sd = np.asarray(sds, float)

    def logpdf(self, x):
        x = np.asarray(x, float)[..., None]
        comp = np.log(self.w) + stats.norm.logpdf(x, self.mu, self.sd)
        return special.logsumexp(comp, axis=-1)

    def pdf(self, x):
        return np.exp(self.logpdf(x))

    def cdf(self, x):
        x = np.asarray(x, float)[..., None]
        return np.sum(self.w * special.ndtr((x - self.mu) / self.sd), axis=-1)

    def sf(self, x):
        x = np.asarray(x, float)[..., None]
        return np.sum(self.w * special.ndtr((self.mu - x) / self.sd), axis=-1)

    def ppf(self, p):
        p_arr = np.atleast_1d(np.asarray(p, float))
        lo = float(np.min(self.mu - 40 * self.sd))
        hi = float(np.max(self.mu + 40 * self.sd))
        out = np.array([optimize.brentq(lambda t: float(self.cdf(t)) - pi, lo, hi, xtol=1e-14, rtol=1e-14)
                        for pi in p_arr])
        return out if np.ndim(p) else float(out[0])

    def mean(self):
        return float(np.sum(self.w * self.mu))

    def std(self):
        m = self.mean()
        return float(math.sqrt(np.sum(self.w * (self.sd ** 2 + self.mu ** 2)) - m * m))


class JohnsonDist(_QuantileMoments):
    """JMP Johnson: Z = gamma + delta * f((X - theta) / sigma).

    family 'Su': f = asinh(y); 'Sb': f = log(y / (1 - y)), 0 < y < 1;
    'Sl': f = log(y), y > 0, sigma = +1 or -1.
    """

    def __init__(self, family, gamma, delta, theta, sigma):
        self.family, self.gamma, self.delta, self.theta, self.sigma = family, gamma, delta, theta, sigma

    def _y(self, x):
        return (np.asarray(x, float) - self.theta) / self.sigma

    def _f(self, y):
        with np.errstate(divide="ignore", invalid="ignore"):
            if self.family == "Su":
                return np.arcsinh(y)
            if self.family == "Sb":
                return np.log(y / (1.0 - y))
            return np.log(y)

    def logpdf(self, x):
        y = self._y(x)
        with np.errstate(divide="ignore", invalid="ignore"):
            if self.family == "Su":
                jac = -0.5 * np.log1p(y * y)
            elif self.family == "Sb":
                jac = -np.log(y) - np.log1p(-y)
                jac = np.where((y > 0) & (y < 1), jac, -np.inf)
            else:
                jac = -np.log(y)
                jac = np.where(y > 0, jac, -np.inf)
            z = self.gamma + self.delta * self._f(y)
            out = math.log(self.delta) - math.log(abs(self.sigma)) + jac + stats.norm.logpdf(z)
        return np.where(np.isfinite(out), out, -np.inf)

    def cdf(self, x):
        y = self._y(x)
        if self.family == "Sb":
            y = np.clip(y, 0.0, 1.0)
        elif self.family == "Sl":
            y = np.maximum(y, 0.0)
        with np.errstate(divide="ignore"):
            c = special.ndtr(self.gamma + self.delta * self._f(y))
        return c if self.sigma > 0 else 1.0 - c

    def ppf(self, p):
        p = np.asarray(p, float)
        if self.sigma < 0:
            p = 1.0 - p
        t = (special.ndtri(p) - self.gamma) / self.delta
        if self.family == "Su":
            y = np.sinh(t)
        elif self.family == "Sb":
            y = special.expit(t)
        else:
            y = np.exp(t)
        return self.theta + self.sigma * y


# ---------------------------------------------------------------------------
# Fit result
# ---------------------------------------------------------------------------

@dataclass
class FitResult:
    key: str
    name: str
    params: Dict[str, float]
    k: int
    n: int
    loglik: float
    dist: object = field(repr=False)
    approximate: bool = False
    note: str = ""

    @property
    def aicc(self) -> float:
        return aicc(self.loglik, self.k, self.n)

    @property
    def minus2loglik(self) -> float:
        return -2.0 * self.loglik

    @property
    def bic(self) -> float:
        return -2.0 * self.loglik + self.k * math.log(self.n)

    def cdf(self, x):
        return self.dist.cdf(x)

    def sf(self, x):
        return self.dist.sf(x)

    def ppf(self, p):
        return self.dist.ppf(p)

    def pdf(self, x):
        return self.dist.pdf(x)

    def params_text(self, digits: int = 6) -> str:
        return ", ".join(f"{k}={v:.{digits}g}" if isinstance(v, (int, float)) else f"{k}={v}"
                         for k, v in self.params.items())


def _clean(x) -> np.ndarray:
    a = np.asarray(x, dtype=float).ravel()
    return a[np.isfinite(a)]


def _result(key, params, k, x, dist, approximate=False, note=""):
    ll = float(np.sum(dist.logpdf(x)))
    if not np.isfinite(ll):
        return None
    return FitResult(key, DISPLAY_NAMES[key], params, k, len(x), ll, dist, approximate, note)


# ---------------------------------------------------------------------------
# Fitters. Each returns a FitResult, or None when the distribution is not
# available for the data (JMP greys those out) or the fit fails.
# ---------------------------------------------------------------------------

def fit_normal(x) -> Optional[FitResult]:
    x = _clean(x)
    if len(x) < 2 or np.ptp(x) == 0:
        return None
    mu, s = float(np.mean(x)), float(np.std(x, ddof=1))
    if not s > 0:
        return None
    return _result("normal", {"mu": mu, "sigma": s}, 2, x, stats.norm(mu, s))


def fit_lognormal(x) -> Optional[FitResult]:
    x = _clean(x)
    if len(x) < 2 or np.any(x <= 0) or np.ptp(x) == 0:
        return None
    lx = np.log(x)
    mu = float(lx.mean())
    sig = float(math.sqrt(np.mean((lx - mu) ** 2)))  # maximum likelihood (n)
    if not sig > 0:
        return None
    return _result("lognormal", {"mu": mu, "sigma": sig}, 2, x, stats.lognorm(sig, 0, math.exp(mu)))


def fit_exponential(x) -> Optional[FitResult]:
    x = _clean(x)
    if len(x) < 2 or np.any(x < 0) or not np.mean(x) > 0 or np.ptp(x) == 0:
        return None
    sigma = float(np.mean(x))
    return _result("exponential", {"sigma": sigma}, 1, x, stats.expon(0, sigma))


def fit_gamma(x) -> Optional[FitResult]:
    x = _clean(x)
    if len(x) < 2 or np.any(x <= 0) or np.ptp(x) == 0:
        return None
    m = float(np.mean(x))
    s = math.log(m) - float(np.mean(np.log(x)))
    if not s > 0:
        return None
    g = lambda a: math.log(a) - special.digamma(a) - s  # decreasing in a
    a0 = (3.0 - s + math.sqrt((s - 3.0) ** 2 + 24.0 * s)) / (12.0 * s)
    lo, hi = a0 / 10.0, a0 * 10.0
    while g(lo) < 0:
        lo /= 10.0
    while g(hi) > 0:
        hi *= 10.0
    a = optimize.brentq(g, lo, hi, xtol=1e-14, rtol=1e-15, maxiter=500)
    sigma = m / a
    return _result("gamma", {"alpha": a, "sigma": sigma}, 2, x, stats.gamma(a, 0, sigma))


def fit_weibull(x) -> Optional[FitResult]:
    x = _clean(x)
    if len(x) < 2 or np.any(x <= 0) or np.ptp(x) == 0:
        return None
    big = float(np.max(x))
    y = x / big  # the profile equation is scale invariant; this avoids overflow
    ly = np.log(y)
    mly = float(ly.mean())

    def g(b):  # increasing in b; root = MLE of the shape
        wts = np.exp(b * ly)
        return float(np.sum(wts * ly) / np.sum(wts)) - 1.0 / b - mly

    lo, hi = 1e-3, 1.0
    while g(hi) < 0:
        hi *= 2.0
        if hi > 1e7:
            return None
    while g(lo) > 0:
        lo /= 10.0
    b = optimize.brentq(g, lo, hi, xtol=1e-14, rtol=1e-15, maxiter=500)
    alpha = big * float(np.mean(np.exp(b * ly))) ** (1.0 / b)
    return _result("weibull", {"alpha": alpha, "beta": b}, 2, x, stats.weibull_min(b, 0, alpha))


def _lev_mle(x):
    """MLE of the largest extreme value (Gumbel max) distribution."""
    c, sc = float(np.mean(x)), float(np.std(x))
    z = (x - c) / sc

    def g(s):  # profile equation for the scale (standardised data)
        w = np.exp(-(z - z.min()) / s)  # shift by the minimum so the exponent never overflows
        return s - (float(np.mean(z)) - float(np.sum(z * w) / np.sum(w)))

    lo, hi = 1e-3, 10.0
    while g(lo) > 0:
        lo /= 10.0
        if lo < 1e-12:
            return None
    while g(hi) < 0:
        hi *= 2.0
    s = optimize.brentq(g, lo, hi, xtol=1e-14, rtol=1e-15, maxiter=500)
    mu = -s * (special.logsumexp(-z / s) - math.log(len(z)))
    return c + sc * mu, sc * s


def fit_lev(x) -> Optional[FitResult]:
    x = _clean(x)
    if len(x) < 2 or np.ptp(x) == 0:
        return None
    r = _lev_mle(x)
    if r is None:
        return None
    mu, sigma = r
    return _result("lev", {"mu": mu, "sigma": sigma}, 2, x, stats.gumbel_r(mu, sigma))


def fit_sev(x) -> Optional[FitResult]:
    x = _clean(x)
    if len(x) < 2 or np.ptp(x) == 0:
        return None
    r = _lev_mle(-x)
    if r is None:
        return None
    mu, sigma = -r[0], r[1]
    return _result("sev", {"mu": mu, "sigma": sigma}, 2, x, stats.gumbel_l(mu, sigma))


def fit_beta(x) -> Optional[FitResult]:
    x = _clean(x)
    if len(x) < 2 or np.any(x <= 0) or np.any(x >= 1) or np.ptp(x) == 0:
        return None
    lx, l1x = float(np.mean(np.log(x))), float(np.mean(np.log1p(-x)))

    def nll(t):
        a, b = math.exp(t[0]), math.exp(t[1])
        return -((a - 1) * lx + (b - 1) * l1x - special.betaln(a, b))

    m, v = float(np.mean(x)), float(np.var(x))
    common = max(m * (1 - m) / v - 1.0, 1e-3)
    t0 = [math.log(max(m * common, 1e-3)), math.log(max((1 - m) * common, 1e-3))]
    res = optimize.minimize(nll, t0, method="BFGS", options={"gtol": 1e-11})
    res = optimize.minimize(nll, res.x, method="Nelder-Mead",
                            options={"xatol": 1e-12, "fatol": 1e-14, "maxiter": 20000})
    a, b = math.exp(res.x[0]), math.exp(res.x[1])
    return _result("beta", {"alpha": a, "beta": b}, 2, x, stats.beta(a, b))


def fit_shash(x) -> Optional[FitResult]:
    x = _clean(x)
    if len(x) < 5 or np.ptp(x) == 0:
        return None
    c, sc = float(np.mean(x)), float(np.std(x, ddof=1))
    z = (x - c) / sc

    def nll(t):
        th, ls, ga, ld = t
        d = SHASHDist(th, math.exp(ls), ga, math.exp(ld))
        v = -float(np.sum(d.logpdf(z)))
        return v if np.isfinite(v) else 1e300

    med = float(np.median(z))
    iqr = float(np.subtract(*np.percentile(z, [75, 25]))) / 1.349 or 1.0
    starts = [(0.0, 0.0, 0.0, 0.0), (med, math.log(iqr), 0.0, 0.0),
              (med, 0.0, 0.5, math.log(0.8)), (med, 0.0, -0.5, math.log(0.8)),
              (med, 0.0, 0.0, math.log(1.5)), (med, 0.0, 0.0, math.log(0.6))]
    best = None
    for s0 in starts:
        r = optimize.minimize(nll, s0, method="BFGS", options={"gtol": 1e-7})
        if best is None or r.fun < best.fun:
            best = r
    # Polish the winner: Nelder-Mead does not depend on the finite-difference gradient.
    best = optimize.minimize(nll, best.x, method="Nelder-Mead",
                             options={"xatol": 1e-10, "fatol": 1e-12, "maxiter": 4000})
    th, ls, ga, ld = best.x
    theta, sigma = c + sc * th, sc * math.exp(ls)
    dist = SHASHDist(theta, sigma, ga, math.exp(ld))
    return _result("shash", {"gamma": ga, "delta": math.exp(ld), "theta": theta, "sigma": sigma}, 4, x, dist)


MIXTURE_SD_FLOOR = 0.01    # component sd >= 1 % of the data sd
MIXTURE_MIN_POINTS = 3.0   # every component must carry at least 3 observations' worth of weight


def _em_mixture(z, m, seed=0, n_random=8, max_iter=2000, tol=1e-10):
    """EM for a normal mixture on standardised data.

    Unconstrained mixture likelihoods are unbounded: a component sitting on a
    single observation with a vanishing sd wins any AICc comparison. The sd
    floor and the minimum component weight rule those degenerate solutions out.

    All starting points run side by side as one array (starts x components x
    observations); each start stops on its own convergence test, exactly as if
    the starts were run one after another, only with far fewer numpy calls.
    """
    n = len(z)
    floor = MIXTURE_SD_FLOOR
    rng = np.random.default_rng(seed)
    order = np.sort(z)
    groups = np.array_split(order, m)
    w0 = [np.full(m, 1.0 / m)]
    mu0 = [np.array([g.mean() for g in groups])]
    sd0 = [np.array([max(g.std(), 0.1) for g in groups])]
    for _ in range(n_random):
        w0.append(np.full(m, 1.0 / m))
        mu0.append(rng.choice(z, m, replace=False))
        sd0.append(np.full(m, 1.0))
    w, mu, sd = np.array(w0, float), np.array(mu0, float), np.array(sd0, float)   # (starts, m)
    prev = np.full(len(w), -np.inf)
    active = np.ones(len(w), dtype=bool)
    zz = z[None, None, :]
    for _ in range(max_iter):
        idx = np.flatnonzero(active)
        if idx.size == 0:
            break
        wa, mua, sda = w[idx], mu[idx], sd[idx]
        zs = (zz - mua[:, :, None]) / sda[:, :, None]
        lp = (np.log(wa) - np.log(sda) - _LOG_SQRT_2PI)[:, :, None] - 0.5 * zs * zs
        top = lp.max(axis=1)
        ll_i = top + np.log(np.exp(lp - top[:, None, :]).sum(axis=1))
        ll = ll_i.sum(axis=1)
        r = np.exp(lp - ll_i[:, None, :])
        nk = r.sum(axis=2) + 1e-300
        new_mu = (r * zz).sum(axis=2) / nk
        new_sd = np.sqrt((r * (zz - new_mu[:, :, None]) ** 2).sum(axis=2) / nk)
        w[idx], mu[idx], sd[idx] = nk / n, new_mu, np.maximum(new_sd, floor)
        converged = np.abs(ll - prev[idx]) < tol * (1.0 + np.abs(ll))
        prev[idx] = ll
        active[idx[converged]] = False
    best = None
    for s_w, s_mu, s_sd in zip(w, mu, sd):
        if np.any(s_w * n < MIXTURE_MIN_POINTS):
            continue
        ll = float(np.sum(NormalMixtureDist(s_w, s_mu, s_sd).logpdf(z)))
        if best is None or ll > best[0]:
            best = (ll, s_w, s_mu, s_sd)
    return best


def _fit_mixture(x, m) -> Optional[FitResult]:
    x = _clean(x)
    if len(x) < 3 * m + 2 or np.ptp(x) == 0:
        return None
    c, sc = float(np.mean(x)), float(np.std(x))
    best = _em_mixture((x - c) / sc, m)
    if best is None:
        return None
    _, w, mu, sd = best
    idx = np.argsort(mu)
    w, mu, sd = w[idx], c + sc * mu[idx], sc * sd[idx]
    params = {}
    for i in range(m):
        params[f"mu{i + 1}"] = float(mu[i])
        params[f"sigma{i + 1}"] = float(sd[i])
        params[f"pi{i + 1}"] = float(w[i])
    key = "mixture2" if m == 2 else "mixture3"
    return _result(key, params, 3 * m - 1, x, NormalMixtureDist(w, mu, sd), approximate=True,
                   note="JMP does not publish its mixture initialisation; EM may reach a different local optimum.")


def fit_mixture2(x):
    return _fit_mixture(x, 2)


def fit_mixture3(x):
    return _fit_mixture(x, 3)


JOHNSON_Z = 0.524  # Slifker & Shapiro (1980) percentile spacing; JMP does not publish its value


def _johnson_from_quantiles(xs, z=JOHNSON_Z, quantiles=None):
    """Slifker & Shapiro (1980) family selection and percentile estimates."""
    ps = special.ndtr(np.array([-3 * z, -z, z, 3 * z]))
    q = quantiles if quantiles is not None else np.quantile(xs, ps, method="weibull")  # (n+1)p, as JMP
    x_m3, x_m1, x_p1, x_p3 = q
    m, n_, p = x_p3 - x_p1, x_m1 - x_m3, x_p1 - x_m1
    if min(m, n_, p) <= 0:
        return None
    mp, np_ = m / p, n_ / p
    d = m * n_ / (p * p)
    mid = 0.5 * (x_p1 + x_m1)
    if abs(d - 1.0) < 1e-3:
        if mp > 1:  # lognormal type, lower bounded
            delta = 2 * z / math.log(mp)
            gamma = delta * math.log((mp - 1) / (p * math.sqrt(mp)))
            theta = mid - 0.5 * p * (mp + 1) / (mp - 1)
            return "Sl", gamma, delta, theta, 1.0
        if np_ > 1:  # mirrored: upper bounded
            delta = 2 * z / math.log(np_)
            gamma = delta * math.log((np_ - 1) / (p * math.sqrt(np_)))
            theta = mid + 0.5 * p * (np_ + 1) / (np_ - 1)
            return "Sl", gamma, delta, theta, -1.0
        return None
    if d > 1.0:
        delta = 2 * z / math.acosh(0.5 * (mp + np_))
        gamma = delta * math.asinh((np_ - mp) / (2 * math.sqrt(d - 1)))
        lam = 2 * p * math.sqrt(d - 1) / ((mp + np_ - 2) * math.sqrt(mp + np_ + 2))
        xi = mid + p * (np_ - mp) / (2 * (mp + np_ - 2))
        return "Su", gamma, delta, xi, lam
    pm, pn = p / m, p / n_
    e = (1 + pm) * (1 + pn)
    if e <= 4.0 or 1.0 / d - 1 <= 0:
        return None
    delta = z / math.acosh(0.5 * math.sqrt(e))
    gamma = delta * math.asinh((pn - pm) * math.sqrt(e - 4) / (2 * (1.0 / d - 1)))
    lam = p * math.sqrt((e - 2) ** 2 - 4) / (1.0 / d - 1)
    xi = mid - 0.5 * lam + p * (pn - pm) / (2 * (1.0 / d - 1))
    return "Sb", gamma, delta, xi, lam


def fit_johnson(x) -> Optional[FitResult]:
    x = _clean(x)
    if len(x) < 10 or np.ptp(x) == 0:
        return None
    est = _johnson_from_quantiles(x)
    if est is None:
        return None
    family, gamma, delta, theta, sigma = est
    if not (delta > 0 and sigma != 0 and np.isfinite([gamma, delta, theta, sigma]).all()):
        return None
    dist = JohnsonDist(family, gamma, delta, theta, sigma)
    k = 3 if family == "Sl" else 4
    params = {"family": family, "gamma": gamma, "delta": delta, "theta": theta, "sigma": sigma}
    r = _result("johnson", params, k, x, dist, approximate=True,
                note="Slifker-Shapiro percentile estimates; JMP's quantile-matching details are unpublished.")
    if r is not None:
        r.name = f"Johnson {family}"
    return r


# Number of estimated parameters JMP counts in AICc (checked against the
# Comparison Details table of the JMP Process 4 example). Johnson Sl has 3.
PARAM_COUNT = {
    "normal": 2, "lognormal": 2, "gamma": 2, "weibull": 2, "exponential": 1, "beta": 2,
    "sev": 2, "lev": 2, "shash": 4, "johnson": 4, "mixture2": 5, "mixture3": 8,
}

FITTERS = {
    "normal": fit_normal, "lognormal": fit_lognormal, "exponential": fit_exponential,
    "gamma": fit_gamma, "weibull": fit_weibull, "beta": fit_beta, "johnson": fit_johnson,
    "shash": fit_shash, "mixture2": fit_mixture2, "mixture3": fit_mixture3,
    "sev": fit_sev, "lev": fit_lev,
}

DISPLAY_NAMES = {
    "normal": "Normal", "lognormal": "Lognormal", "exponential": "Exponential",
    "gamma": "Gamma", "weibull": "Weibull", "beta": "Beta", "johnson": "Johnson",
    "shash": "SHASH", "mixture2": "Mixture of 2 Normals", "mixture3": "Mixture of 3 Normals",
    "sev": "SEV", "lev": "LEV",
}


def fit(x, key: str) -> Optional[FitResult]:
    """Fit one distribution by key ('normal', 'lognormal', ...)."""
    try:
        return FITTERS[key](x)
    except (ValueError, ArithmeticError, RuntimeError, np.linalg.LinAlgError):
        return None


def best_fit(x, candidates: Optional[Sequence[str]] = None, jmp_version: int = 19) -> List[FitResult]:
    """All available fits sorted by AICc ascending (first = JMP Best Fit)."""
    keys = list(candidates) if candidates else (BEST_FIT_ORDER_19 if jmp_version >= 19 else BEST_FIT_ORDER_18)
    if np.ptp(_clean(x)) == 0:  # no variation: capability is undefined, as in JMP
        return []
    fits = [f for f in (fit(x, k) for k in keys) if f is not None and np.isfinite(f.aicc)]
    return sorted(fits, key=lambda f: f.aicc)


# ---------------------------------------------------------------------------
# Capability
# ---------------------------------------------------------------------------

@dataclass
class Capability:
    distribution: str
    n: int
    mean: float
    std: float
    lsl: Optional[float]
    usl: Optional[float]
    target: Optional[float]
    ppk: Optional[float] = None
    ppl: Optional[float] = None
    ppu: Optional[float] = None
    pp: Optional[float] = None
    cpm: Optional[float] = None
    cpm_within: Optional[float] = None
    cpk: Optional[float] = None
    cpl: Optional[float] = None
    cpu: Optional[float] = None
    cp: Optional[float] = None
    within_sigma: Optional[float] = None
    expected_below: Optional[float] = None   # percent, overall
    expected_above: Optional[float] = None
    expected_outside: Optional[float] = None
    expected_within_below: Optional[float] = None
    expected_within_above: Optional[float] = None
    expected_within_outside: Optional[float] = None
    observed_below: Optional[float] = None
    observed_above: Optional[float] = None
    observed_outside: Optional[float] = None
    method: str = "Percentiles"
    approximate: bool = False

    def as_dict(self) -> Dict[str, object]:
        return dict(self.__dict__)


def _div(a, b):
    if a is None or b is None or b == 0 or not np.isfinite(b):
        return None
    return float(a / b)


def _min_present(*vals):
    present = [v for v in vals if v is not None]
    return min(present) if present else None


def moving_range_sigma(x) -> Optional[float]:
    """JMP within sigma without subgroups: average |x_i - x_{i-1}| / d2(2)."""
    x = _clean(x)
    if len(x) < 2:
        return None
    return float(np.mean(np.abs(np.diff(x)))) / D2_SPAN2


def _observed(x, lsl, usl, cap: Capability):
    n = len(x)
    below = float(np.sum(x < lsl)) / n * 100 if lsl is not None else 0.0
    above = float(np.sum(x > usl)) / n * 100 if usl is not None else 0.0
    cap.observed_below, cap.observed_above, cap.observed_outside = below, above, below + above


def _normal_side_indices(mu, sigma, lsl, usl, target):
    lo = _div(None if lsl is None else mu - lsl, 3 * sigma)
    hi = _div(None if usl is None else usl - mu, 3 * sigma)
    both = _div(None if lsl is None or usl is None else usl - lsl, 6 * sigma)
    cpm = None
    if target is not None and sigma > 0:
        sides = []
        if lsl is not None:
            sides.append(target - lsl)
        if usl is not None:
            sides.append(usl - target)
        if sides:
            cpm = min(sides) / (3 * sigma * math.sqrt(1 + ((mu - target) / sigma) ** 2))
    return lo, hi, both, cpm


def capability(x, fitted: FitResult, lsl=None, usl=None, target=None,
               within_sigma: Optional[float] = None) -> Capability:
    """Capability indices for data x with an already fitted distribution.

    within_sigma overrides the moving-range estimate (e.g. a historical sigma).
    """
    x_all = np.asarray(x, dtype=float).ravel()
    x = _clean(x_all)
    cap = Capability(fitted.name, len(x), float(np.mean(x)), float(np.std(x, ddof=1)) if len(x) > 1 else float("nan"),
                     lsl, usl, target, approximate=fitted.approximate)
    _observed(x, lsl, usl, cap)

    below = float(fitted.cdf(lsl)) * 100 if lsl is not None else 0.0
    above = float(fitted.sf(usl)) * 100 if usl is not None else 0.0
    cap.expected_below = below if lsl is not None else None
    cap.expected_above = above if usl is not None else None
    cap.expected_outside = below + above

    if fitted.key == "normal":
        mu, sigma = fitted.params["mu"], fitted.params["sigma"]
        cap.ppl, cap.ppu, cap.pp, cap.cpm = _normal_side_indices(mu, sigma, lsl, usl, target)
        cap.ppk = _min_present(cap.ppl, cap.ppu)
        cap.method = "Normal"
        sw = within_sigma if within_sigma is not None else moving_range_sigma(x_all[np.isfinite(x_all)])
        cap.within_sigma = sw
        if sw and sw > 0:
            cap.cpl, cap.cpu, cap.cp, cap.cpm_within = _normal_side_indices(mu, sw, lsl, usl, target)
            cap.cpk = _min_present(cap.cpl, cap.cpu)
            wb = float(stats.norm.cdf(lsl, mu, sw)) * 100 if lsl is not None else 0.0
            wa = float(stats.norm.sf(usl, mu, sw)) * 100 if usl is not None else 0.0
            cap.expected_within_below = wb if lsl is not None else None
            cap.expected_within_above = wa if usl is not None else None
            cap.expected_within_outside = wb + wa
        return cap

    p_lo, p_mid, p_hi = (float(v) for v in fitted.ppf(np.array([P_LO, P_MID, P_HI])))
    cap.ppl = _div(None if lsl is None else p_mid - lsl, p_mid - p_lo)
    cap.ppu = _div(None if usl is None else usl - p_mid, p_hi - p_mid)
    cap.pp = _div(None if lsl is None or usl is None else usl - lsl, p_hi - p_lo)
    cap.ppk = _min_present(cap.ppl, cap.ppu)
    if target is not None:
        sides = []
        if lsl is not None and p_mid > p_lo:
            sides.append((target - lsl) / (p_mid - p_lo))
        if usl is not None and p_hi > p_mid:
            sides.append((usl - target) / (p_hi - p_mid))
        fm, fs = float(fitted.dist.mean()), float(fitted.dist.std())
        if sides and fs > 0:
            cap.cpm = min(sides) / math.sqrt(1 + ((fm - target) / fs) ** 2)
    return cap


def analyze(x, lsl=None, usl=None, target=None, distribution: Optional[str] = None,
            jmp_version: int = 19):
    """Fit (Best Fit unless a distribution key is given) and compute capability.

    Returns (capability, chosen_fit, all_fits_sorted_by_aicc).
    """
    fits = best_fit(x, jmp_version=jmp_version)
    if not fits:
        raise ValueError("No distribution could be fitted to the data")
    chosen = fits[0]
    if distribution is not None:
        match = [f for f in fits if f.key == distribution]
        chosen = match[0] if match else fit(x, distribution)
        if chosen is None:
            raise ValueError(f"{distribution} is not available for this data")
    return capability(x, chosen, lsl, usl, target), chosen, fits


def fit_from_params(key: str, params: Dict[str, float], n: int = 0) -> FitResult:
    """Build a FitResult from published parameters (used to check against JMP reports)."""
    if key == "normal":
        dist = stats.norm(params["mu"], params["sigma"])
    elif key == "lognormal":
        dist = stats.lognorm(params["sigma"], 0, math.exp(params["mu"]))
    elif key == "gamma":
        dist = stats.gamma(params["alpha"], 0, params["sigma"])
    elif key == "weibull":
        dist = stats.weibull_min(params["beta"], 0, params["alpha"])
    elif key == "exponential":
        dist = stats.expon(0, params["sigma"])
    elif key == "beta":
        dist = stats.beta(params["alpha"], params["beta"])
    elif key == "sev":
        dist = stats.gumbel_l(params["mu"], params["sigma"])
    elif key == "lev":
        dist = stats.gumbel_r(params["mu"], params["sigma"])
    elif key == "shash":
        dist = SHASHDist(params["theta"], params["sigma"], params["gamma"], params["delta"])
    elif key == "johnson":
        dist = JohnsonDist(params["family"], params["gamma"], params["delta"], params["theta"], params["sigma"])
    elif key in ("mixture2", "mixture3"):
        m = 2 if key == "mixture2" else 3
        dist = NormalMixtureDist([params[f"pi{i}"] for i in range(1, m + 1)],
                                 [params[f"mu{i}"] for i in range(1, m + 1)],
                                 [params[f"sigma{i}"] for i in range(1, m + 1)])
    else:
        raise KeyError(key)
    return FitResult(key, DISPLAY_NAMES[key], dict(params), 0, n, float("nan"), dist)


def iter_keys(jmp_version: int = 19) -> Iterable[str]:
    return iter(BEST_FIT_ORDER_19 if jmp_version >= 19 else BEST_FIT_ORDER_18)
