"""Deterministic generalized Runge interpolation benchmark engine."""

from __future__ import annotations

import inspect
from dataclasses import dataclass

import numpy as np
from scipy.interpolate import BarycentricInterpolator, CubicSpline, PchipInterpolator

from expcite.schemas import METHOD_LABELS, ExperimentConfig, MetricRecord

SOLVER_REL_POSIX_PATH = "src/expcite/core/runge.py"


@dataclass(frozen=True)
class CurveData:
    """Evaluated dense grid curves for visualization."""

    x_eval: np.ndarray
    y_true: np.ndarray
    # Mapping: n -> method -> y_pred
    predictions: dict[int, dict[str, np.ndarray]]
    # Mapping: method -> list of L_inf errors aligned with config.n_list
    linf_by_method: dict[str, list[float]]
    # Mapping: method -> list of L_2 (discrete RMS) errors aligned with config.n_list
    l2_by_method: dict[str, list[float]]


def runge_function(x: np.ndarray, alpha: float) -> np.ndarray:
    """Evaluate generalized Runge function f(x) = 1 / (1 + alpha * x^2)."""
    return 1.0 / (1.0 + alpha * np.square(x))


def chebyshev_lobatto_nodes(n: int, domain: tuple[float, float]) -> np.ndarray:
    """Return n+1 Chebyshev-Lobatto (2nd kind) nodes in ascending order on [a, b]."""
    a, b = domain
    k = np.arange(n + 1, dtype=np.float64)
    # cos(k*pi/n) runs from +1 down to -1; sort ascending to [-1, +1]
    t = np.sort(np.cos(np.pi * k / float(n)))
    return 0.5 * (a + b) + 0.5 * (b - a) * t


def format_latex_sci(value: float, format_spec: str = ".3e") -> str:
    """Format a float as clean LaTeX scientific notation, e.g. 3.671 \\times 10^{-2}."""
    formatted = format(value, format_spec)
    if "e" not in formatted and "E" not in formatted:
        return formatted
    mantissa, exp_str = formatted.lower().split("e", 1)
    exp_int = int(exp_str)
    return rf"{mantissa} \times 10^{{{exp_int}}}"


def _interpolate_method(
    method: str,
    n: int,
    alpha: float,
    domain: tuple[float, float],
    x_eval: np.ndarray,
) -> np.ndarray:
    a, b = domain
    x_eq = np.linspace(a, b, n + 1, dtype=np.float64)
    y_eq = runge_function(x_eq, alpha)

    if method == "lagrange_equidistant":
        interp = BarycentricInterpolator(x_eq, y_eq)
        return np.asarray(interp(x_eval), dtype=np.float64)

    if method == "lagrange_chebyshev":
        x_cheb = chebyshev_lobatto_nodes(n, domain)
        y_cheb = runge_function(x_cheb, alpha)
        interp = BarycentricInterpolator(x_cheb, y_cheb)
        return np.asarray(interp(x_eval), dtype=np.float64)

    if method == "cubic_spline":
        interp = CubicSpline(x_eq, y_eq, bc_type="not-a-knot")
        return np.asarray(interp(x_eval), dtype=np.float64)

    if method == "pchip":
        interp = PchipInterpolator(x_eq, y_eq)
        return np.asarray(interp(x_eval), dtype=np.float64)

    raise ValueError(f"Unsupported interpolation method: {method}")


def evaluate_run(config: ExperimentConfig) -> tuple[dict[str, MetricRecord], CurveData]:
    """Run all configured interpolation methods and return traceable metrics + curve data."""
    try:
        source_line = inspect.getsourcelines(evaluate_run)[1]
    except OSError:
        source_line = evaluate_run.__code__.co_firstlineno
    source_ref = f"{SOLVER_REL_POSIX_PATH}:evaluate_run:{source_line}"

    a, b = config.domain
    x_eval = np.linspace(a, b, config.eval_points, dtype=np.float64)
    y_true = runge_function(x_eval, config.alpha)

    metrics: dict[str, MetricRecord] = {}
    predictions: dict[int, dict[str, np.ndarray]] = {}
    linf_by_method: dict[str, list[float]] = {m: [] for m in config.methods}
    l2_by_method: dict[str, list[float]] = {m: [] for m in config.methods}

    for n in config.n_list:
        predictions[n] = {}
        for method in config.methods:
            y_pred = _interpolate_method(method, n, config.alpha, config.domain, x_eval)
            predictions[n][method] = y_pred

            err = np.abs(y_pred - y_true)
            linf_val = float(np.max(err))
            l2_val = float(np.sqrt(np.mean(np.square(err))))

            linf_by_method[method].append(linf_val)
            l2_by_method[method].append(l2_val)

            method_label = METHOD_LABELS.get(method, method)
            linf_id = f"runge.n{n}.{method}.linf"
            l2_id = f"runge.n{n}.{method}.l2"

            metrics[linf_id] = MetricRecord(
                metric_id=linf_id,
                label=f"{method_label} L_inf Error (n={n})",
                method=method,
                n=n,
                norm="L_inf",
                raw_value=linf_val,
                display_value=format(linf_val, ".3e"),
                latex_value=format_latex_sci(linf_val, ".3e"),
                format_spec=".3e",
                unit="dimensionless",
                formula_desc=f"max_{{x in grid}} |P_{n}^{{{method}}}(x) - 1/(1 + alpha*x^2)|",
                source_ref=source_ref,
            )

            metrics[l2_id] = MetricRecord(
                metric_id=l2_id,
                label=f"{method_label} L_2 (RMS) Error (n={n})",
                method=method,
                n=n,
                norm="L_2",
                raw_value=l2_val,
                display_value=format(l2_val, ".3e"),
                latex_value=format_latex_sci(l2_val, ".3e"),
                format_spec=".3e",
                unit="dimensionless",
                formula_desc=f"sqrt((1/M) * sum_{{i=1..M}} (P_{n}^{{{method}}}(x_i) - 1/(1 + alpha*x_i^2))^2)",
                source_ref=source_ref,
            )

    curves = CurveData(
        x_eval=x_eval,
        y_true=y_true,
        predictions=predictions,
        linf_by_method=linf_by_method,
        l2_by_method=l2_by_method,
    )
    return metrics, curves
