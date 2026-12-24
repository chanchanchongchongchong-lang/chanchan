"""Pydantic v2 data contracts for expcite experiments, provenance, and audits."""

from __future__ import annotations

import hashlib
import json
from typing import Literal

from pydantic import BaseModel, Field, FiniteFloat, field_validator

MethodName = Literal[
    "lagrange_equidistant",
    "lagrange_chebyshev",
    "cubic_spline",
    "pchip",
]

DEFAULT_METHODS: list[MethodName] = [
    "lagrange_equidistant",
    "lagrange_chebyshev",
    "cubic_spline",
    "pchip",
]

METHOD_LABELS: dict[str, str] = {
    "lagrange_equidistant": "Equidistant Lagrange",
    "lagrange_chebyshev": "Chebyshev-Lobatto Lagrange",
    "cubic_spline": "Cubic Spline (not-a-knot)",
    "pchip": "PCHIP",
}


class ExperimentConfig(BaseModel):
    """Canonical experiment parameter configuration."""

    alpha: FiniteFloat = Field(default=25.0, gt=0.0, description="Runge steepness parameter alpha > 0.")
    domain: tuple[FiniteFloat, FiniteFloat] = Field(default=(-1.0, 1.0), description="Interpolation interval [a, b].")
    eval_points: int = Field(default=2001, ge=101, description="Dense evaluation grid size.")
    methods: list[MethodName] = Field(default_factory=lambda: list(DEFAULT_METHODS))
    n_list: list[int] = Field(default_factory=lambda: [8, 12, 16, 20])

    @field_validator("domain")
    @classmethod
    def _validate_domain(cls, v: tuple[float, float]) -> tuple[float, float]:
        if v[0] >= v[1]:
            raise ValueError(f"domain start must be strictly less than end, got {v}")
        return (float(v[0]), float(v[1]))

    @field_validator("n_list")
    @classmethod
    def _validate_n_list(cls, v: list[int]) -> list[int]:
        if not v:
            raise ValueError("n_list must not be empty")
        cleaned = sorted({int(n) for n in v})
        if any(n < 2 for n in cleaned):
            raise ValueError(f"all polynomial degrees n must be >= 2, got {cleaned}")
        return cleaned

    @field_validator("methods")
    @classmethod
    def _validate_methods(cls, v: list[MethodName]) -> list[MethodName]:
        if not v:
            raise ValueError("methods must not be empty")
        # Preserve canonical order without duplicates
        seen: set[str] = set()
        out: list[MethodName] = []
        for m in v:
            if m not in seen:
                seen.add(m)
                out.append(m)
        return out

    def canonical_dict(self) -> dict:
        """Return deterministic, JSON-serializable parameter mapping."""
        return {
            "alpha": float(self.alpha),
            "domain": [float(self.domain[0]), float(self.domain[1])],
            "eval_points": int(self.eval_points),
            "methods": list(self.methods),
            "n_list": [int(n) for n in self.n_list],
        }

    def compute_params_hash(self) -> str:
        """Compute deterministic 12-char SHA-256 prefix over canonical parameters."""
        payload = json.dumps(self.canonical_dict(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]

    def build_reproduce_cmd(self) -> str:
        """Return a copy-pasteable CLI command to reproduce this exact experiment."""
        nodes_str = ",".join(str(n) for n in self.n_list)
        cmd = f"expcite run --alpha {self.alpha:g} --nodes {nodes_str} --eval-points {self.eval_points}"
        if self.domain != (-1.0, 1.0):
            cmd += f" --domain {self.domain[0]:g},{self.domain[1]:g}"
        if self.methods != DEFAULT_METHODS:
            cmd += f" --methods {','.join(self.methods)}"
        return cmd


class MetricRecord(BaseModel):
    """Single traceable numerical metric with full citation metadata."""

    metric_id: str
    label: str
    method: str
    n: int
    norm: Literal["L_inf", "L_2"]
    raw_value: FiniteFloat
    display_value: str
    latex_value: str
    format_spec: str = ".3e"
    unit: str = "dimensionless"
    formula_desc: str
    source_ref: str


class EnvironmentInfo(BaseModel):
    """Reproducibility fingerprint of the runtime environment and solver source."""

    python: str
    numpy: str
    scipy: str
    git_commit: str | None = None
    git_dirty: bool | None = None
    solver_file_sha256: str


class ArtifactInfo(BaseModel):
    """Run-directory relative POSIX path and SHA-256 digest for an output artifact."""

    path: str
    sha256: str


class ProvenanceRecord(BaseModel):
    """Single source of truth for an experiment run (provenance.json)."""

    schema_version: str = "1.0.0"
    run_id: str
    created_at_utc: str
    experiment_name: str = "generalized_runge_interpolation"
    params: ExperimentConfig
    params_hash: str
    environment: EnvironmentInfo
    reproduce_cmd: str
    artifacts: dict[str, ArtifactInfo] = Field(default_factory=dict)
    metrics: dict[str, MetricRecord] = Field(default_factory=dict)


FindingSeverity = Literal["ERROR", "WARNING", "PASS"]
FindingCode = Literal[
    "PASS",
    "VALUE_MISMATCH",
    "STALE_RUN",
    "UNKNOWN_METRIC_ID",
    "UNANCHORED_NUMBER",
]


class HistoricalMatch(BaseModel):
    """Historical experiment run whose metric matches a mismatched manuscript claim."""

    run_id: str
    params_hash: str
    alpha: FiniteFloat
    domain: tuple[FiniteFloat, FiniteFloat]
    n_list: list[int]
    eval_points: int
    created_at_utc: str
    display_value: str


class VerifyFinding(BaseModel):
    """Individual finding produced by the deterministic manuscript auditor."""

    code: FindingCode
    severity: FindingSeverity
    line: int
    metric_id: str | None = None
    reported_text: str | None = None
    expected_display: str | None = None
    raw_value: FiniteFloat | None = None
    abs_diff: FiniteFloat | None = None
    tolerance: FiniteFloat | None = None
    matched_historical_run: HistoricalMatch | None = None
    message: str


class VerifyReport(BaseModel):
    """Structured audit report returned by `expcite verify`."""

    document_path: str
    provenance_run_id: str
    provenance_params_hash: str
    document_params_hash: str | None = None
    strict: bool = False
    passed: bool
    exit_code: int
    checked_anchors: int = 0
    error_count: int = 0
    warning_count: int = 0
    findings: list[VerifyFinding] = Field(default_factory=list)
