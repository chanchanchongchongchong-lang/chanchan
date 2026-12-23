"""Tests for Decimal Half-ULP precision verification."""

from __future__ import annotations

import pytest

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
