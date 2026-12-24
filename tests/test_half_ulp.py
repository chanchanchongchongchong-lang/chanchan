"""Tests for Decimal Half-ULP precision verification, FiniteFloat, guard bounds, and negative zero."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from expcite.schemas import ExperimentConfig, MetricRecord
from expcite.verify.auditor import check_half_ulp

RAW_VALUE = 0.0367128990693


@pytest.mark.parametrize(
    ("reported", "expected_pass"),
    [
        ("3.671e-02", True),
        ("0.037", True),
        ("0.0370", False),  # trailing zero tightens precision to +/- 0.00005
        ("3.672e-02", False),  # +1 ULP
        ("6.256e-03", False),  # stale value from alpha=10.0
        (r"$3.671 \times 10^{-2}$", True),
        (r"3.671\times10^{-2}", True),
        (r"3.671 \cdot 10^{-2}", True),
        (r"$3.672 \times 10^{-2}$", False),
    ],
)
def test_check_half_ulp_variants(reported: str, expected_pass: bool) -> None:
    """Verify Half-ULP comparison preserves trailing-zero precision and handles LaTeX sci notation."""
    passed, abs_diff, tolerance = check_half_ulp(reported, RAW_VALUE)
    assert passed is expected_pass
    assert abs_diff >= 0.0
    assert tolerance > 0.0


def test_half_ulp_guard_does_not_inflate_on_large_magnitude() -> None:
    """Guard must be capped at min(1e-12*|d_true|, half_ulp*1e-3) so large values cannot bypass Half-ULP."""
    large_val = 1e12
    passed_exact, _, tol = check_half_ulp("1000000000000.00", large_val)
    assert passed_exact is True
    assert tol <= 0.00501

    # +1 ULP at 2 decimal places must fail (old 1e-9*|d_true| guard was 1000.0 and falsely passed!)
    passed_off, _, _ = check_half_ulp("1000000000000.01", large_val)
    assert passed_off is False


def test_half_ulp_negative_zero_normalization() -> None:
    """Negative zero (-0.0 / -0.000) normalizes to zero while preserving reported decimal precision."""
    ok1, diff1, tol1 = check_half_ulp("-0.000", 0.0)
    assert ok1 is True
    assert diff1 == 0.0
    assert pytest.approx(tol1) == 0.0005

    ok2, diff2, _ = check_half_ulp("0.000", -0.0)
    assert ok2 is True
    assert diff2 == 0.0

    ok3, _, _ = check_half_ulp("-0.000", 0.001)
    assert ok3 is False


def test_finite_float_rejects_nan_and_inf() -> None:
    """Schemas and check_half_ulp reject NaN and Inf values."""
    with pytest.raises(ValidationError):
        ExperimentConfig(alpha=float("inf"))
    with pytest.raises(ValidationError):
        ExperimentConfig(domain=(float("nan"), 1.0))
    with pytest.raises(ValidationError):
        MetricRecord(
            metric_id="m",
            label="m",
            method="pchip",
            n=8,
            norm="L_inf",
            raw_value=float("nan"),
            display_value="nan",
            latex_value="nan",
            formula_desc="x",
            source_ref="s",
        )
    with pytest.raises(ValueError):
        check_half_ulp("0.0", float("nan"))
    with pytest.raises(ValueError):
        check_half_ulp("0.0", float("inf"))

