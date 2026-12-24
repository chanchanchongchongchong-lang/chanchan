"""Pydantic v2 data contracts for expcite experiments, provenance, and audits."""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any, Literal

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


def normalize_canonical_value(value: Any) -> Any:
    """Recursively normalize floats (converting -0.0 to +0.0 and rejecting NaN/Inf) for deterministic hashing."""
    if isinstance(value, bool) or value is None or isinstance(value, (int, str)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"Non-finite float not allowed in params: {value!r}")
        return 0.0 if value == 0.0 else float(value)
    if isinstance(value, (list, tuple)):
        return [normalize_canonical_value(item) for item in value]
    if isinstance(value, dict):
        return {str(k): normalize_canonical_value(v) for k, v in value.items()}
    raise TypeError(f"Unsupported parameter value type for canonical serialization: {type(value).__name__}")


def compute_params_hash(params: dict[str, Any]) -> str:
    """Compute deterministic 12-char SHA-256 prefix over canonicalized parameters."""
    canonical = normalize_canonical_value(params)
    payload = json.dumps(canonical, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]


class ExperimentConfig(BaseModel):
    """Canonical parameter configuration for the built-in Generalized Runge benchmark."""

    alpha: FiniteFloat = Field(default=25.0, gt=0.0, description="Runge steepness parameter alpha > 0.")
    domain: tuple[FiniteFloat, FiniteFloat] = Field(default=(-1.0, 1.0), description="Interpolation interval [a, b].")
    eval_points: int = Field(default=2001, ge=101, description="Dense evaluation grid size.")
    methods: list[MethodName] = Field(default_factory=lambda: list(DEFAULT_METHODS))
    n_list: list[int] = Field(default_factory=lambda: [8, 12, 16, 20])

    @field_validator("domain")
    @classmethod
    def _validate_domain(cls, v: tuple[float, float]) -> tuple[float, float]:
        a = 0.0 if v[0] == 0.0 else float(v[0])
        b = 0.0 if v[1] == 0.0 else float(v[1])
        if a >= b:
            raise ValueError(f"domain start must be strictly less than end, got {v}")
        return (a, b)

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
        seen: set[str] = set()
        out: list[MethodName] = []
        for m in v:
            if m not in seen:
                seen.add(m)
                out.append(m)
        return out

    def canonical_dict(self) -> dict[str, Any]:
        """Return deterministic, JSON-serializable parameter mapping with -0.0 normalized to +0.0."""
        return normalize_canonical_value(
            {
                "alpha": float(self.alpha),
                "domain": [float(self.domain[0]), float(self.domain[1])],
                "eval_points": int(self.eval_points),
                "methods": list(self.methods),
                "n_list": [int(n) for n in self.n_list],
            }
        )

    def compute_params_hash(self) -> str:
        """Compute deterministic 12-char SHA-256 prefix over canonical parameters."""
        return compute_params_hash(self.canonical_dict())

    def build_reproduce_cmd(self) -> str:
        """Return a copy-pasteable CLI command to reproduce this exact experiment."""
        nodes_str = ",".join(str(n) for n in self.n_list)
        cmd = f"expcite demo runge --alpha {self.alpha:g} --nodes {nodes_str} --eval-points {self.eval_points}"
        if self.domain != (-1.0, 1.0):
            cmd += f" --domain {self.domain[0]:g},{self.domain[1]:g}"
        if self.methods != DEFAULT_METHODS:
            cmd += f" --methods {','.join(self.methods)}"
        return cmd


class MetricRecord(BaseModel):
    """Single traceable numerical metric with optional domain-specific metadata."""

    metric_id: str
    label: str
    raw_value: FiniteFloat
    display_value: str
    latex_value: str
    format_spec: str = ".3e"
    unit: str = "dimensionless"
    method: str | None = None
    n: int | None = None
    norm: Literal["L_inf", "L_2"] | None = None
    formula_desc: str | None = None
    source_ref: str | None = None
    tags: dict[str, Any] = Field(default_factory=dict)


class EnvironmentInfo(BaseModel):
    """Reproducibility fingerprint of the runtime environment and optional solver source."""

    python: str
    numpy: str | None = None
    scipy: str | None = None
    git_commit: str | None = None
    git_dirty: bool | None = None
    solver_file_sha256: str | None = None


class ArtifactInfo(BaseModel):
    """Run-directory relative POSIX path and SHA-256 digest for an output artifact."""

    path: str
    sha256: str


class ProvenanceRecord(BaseModel):
    """Single source of truth for any experiment run (provenance.json)."""

    schema_version: str = "1.2.0"
    run_id: str
    created_at_utc: str
    experiment_name: str = "custom_experiment"
    params: dict[str, Any] = Field(default_factory=dict)
    params_hash: str
    environment: EnvironmentInfo
    reproduce_cmd: str = ""
    artifacts: dict[str, ArtifactInfo] = Field(default_factory=dict)
    metrics: dict[str, MetricRecord] = Field(default_factory=dict)

    @field_validator("params", mode="before")
    @classmethod
    def _coerce_params(cls, v: Any) -> dict[str, Any]:
        if isinstance(v, ExperimentConfig):
            return v.canonical_dict()
        if v is None:
            return {}
        if isinstance(v, dict):
            return normalize_canonical_value(v)
        raise ValueError(f"params must be a dict or ExperimentConfig, got {type(v).__name__}")


FindingSeverity = Literal["ERROR", "WARNING", "PASS"]
FindingCode = Literal[
    "PASS",
    "VALUE_MISMATCH",
    "STALE_RUN",
    "UNKNOWN_METRIC_ID",
    "UNANCHORED_NUMBER",
    "INVALID_META",
]


class HistoricalMatch(BaseModel):
    """Generic historical experiment run whose metric matches a mismatched manuscript claim."""

    run_id: str
    params_hash: str
    params: dict[str, Any] = Field(default_factory=dict)
    created_at_utc: str
    display_value: str
    matched_raw_value: FiniteFloat
    candidate_count: int = 1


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
