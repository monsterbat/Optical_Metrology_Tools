#!/usr/bin/env python3
"""
AICc distribution fitting - compatibility layer.

Older callers use AICcCalculator; the fitting itself lives in
src.core.capability_engine so every screen ranks distributions the same way
JMP's Process Capability Best Fit does.
"""

from typing import Dict, Optional, Tuple

import numpy as np

from src.core import capability_engine as ce


class AICcCalculator:
    """AICc ranking of the JMP Best Fit candidates."""

    def __init__(self, jmp_version: int = 19):
        self.jmp_version = jmp_version
        self.results = {}

    @staticmethod
    def calculate_aicc(log_likelihood: float, n_params: int, n_samples: int) -> float:
        """AICc = -2 ln L + 2k + 2k(k+1)/(n-k-1)."""
        return ce.aicc(log_likelihood, n_params, n_samples)

    @staticmethod
    def _wrap(key: str, data) -> Tuple[Optional[Dict], float]:
        fitted = ce.fit(np.asarray(data, dtype=float), key)
        if fitted is None:
            return None, np.inf
        return dict(fitted.params), fitted.aicc

    def fit_normal(self, data):
        return self._wrap("normal", data)

    def fit_lognormal(self, data):
        return self._wrap("lognormal", data)

    def fit_gamma(self, data):
        return self._wrap("gamma", data)

    def fit_weibull(self, data):
        return self._wrap("weibull", data)

    def fit_exponential(self, data):
        return self._wrap("exponential", data)

    def calculate_all_distributions(self, data, column_name: str = "") -> Dict[str, float]:
        """AICc of every available candidate, best first: {display name: AICc}."""
        fits = ce.best_fit(np.asarray(data, dtype=float), jmp_version=self.jmp_version)
        self.results[column_name] = fits
        return {f.name + (" (approx.)" if f.approximate else ""): f.aicc for f in fits}
