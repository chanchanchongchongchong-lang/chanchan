"""Tests for the deterministic generalized Runge benchmark engine."""

from __future__ import annotations

import pytest

from expcite.core.runge import evaluate_run
from expcite.schemas import ExperimentConfig


def test_benchmark_exact_values_alpha_25_and_10() -> None:
    """Verify canonical benchmark metrics for alpha=25.0 and alpha=10.0."""
    cfg_25 = ExperimentConfig(alpha=25.0)
    metrics_25, _ = evaluate_run(cfg_25)

    m25 = metrics_25["runge.n16.lagrange_chebyshev.linf"]
    assert m25.display_value == "3.671e-02"
    assert m25.raw_value == pytest.approx(0.0367128990693173, abs=1e-9)

    cfg_10 = ExperimentConfig(alpha=10.0)
    metrics_10, _ = evaluate_run(cfg_10)

    m10 = metrics_10["runge.n16.lagrange_chebyshev.linf"]
    assert m10.display_value == "6.256e-03"


def test_runge_oscillation_and_method_convergence() -> None:
    """Equidistant Lagrange diverges (n=20 > n=8) while Chebyshev and Cubic Spline converge."""
    cfg = ExperimentConfig(alpha=25.0)
    metrics, _ = evaluate_run(cfg)

    eq_n8 = metrics["runge.n8.lagrange_equidistant.linf"].raw_value
    eq_n20 = metrics["runge.n20.lagrange_equidistant.linf"].raw_value
    assert eq_n20 > eq_n8

    cheb_n8 = metrics["runge.n8.lagrange_chebyshev.linf"].raw_value
    cheb_n20 = metrics["runge.n20.lagrange_chebyshev.linf"].raw_value
    assert cheb_n20 < cheb_n8

    spline_n8 = metrics["runge.n8.cubic_spline.linf"].raw_value
    spline_n20 = metrics["runge.n20.cubic_spline.linf"].raw_value
    assert spline_n20 < spline_n8


def test_params_hash_determinism() -> None:
    """Identical configs produce identical deterministic hashes; changing alpha alters the hash."""
    cfg_a = ExperimentConfig(alpha=25.0)
    cfg_b = ExperimentConfig(alpha=25.0)
    cfg_c = ExperimentConfig(alpha=10.0)

    hash_a = cfg_a.compute_params_hash()
    hash_b = cfg_b.compute_params_hash()
    hash_c = cfg_c.compute_params_hash()

    assert hash_a == "932d0b0337af"
    assert hash_a == hash_b
    assert hash_c != hash_a
