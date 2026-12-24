"""Universal metric ingestion (flat JSON / flat CSV) and 3-line Python `expcite.record()` SDK."""

from __future__ import annotations

import csv
import json
import math
import re
from pathlib import Path
from typing import Any

from expcite.core.provenance import (
    build_provenance_record,
    register_artifact,
    write_latest_pointer,
    write_provenance,
)
from expcite.schemas import MetricRecord, ProvenanceRecord, normalize_canonical_value

METRIC_ID_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
MAX_INGEST_METRICS = 2000


def format_latex_value(value: float, format_spec: str = ".4g") -> str:
    """Format a float into clean LaTeX representation (converting e-notation to \\times 10^{...})."""
    formatted = format(value, format_spec)
    if "e" not in formatted and "E" not in formatted:
        return formatted
    mantissa, exp_str = formatted.lower().split("e", 1)
    exp_int = int(exp_str)
    return rf"{mantissa} \times 10^{{{exp_int}}}"


def _default_format_spec(value: float) -> str:
    av = abs(value)
    if av == 0.0:
        return ".4f"
    if 1e-3 <= av < 1e4:
        return ".4f"
    return ".3e"


def _build_metric_record(metric_id: str, spec: float | int | dict[str, Any]) -> MetricRecord:
    mid = metric_id.strip()
    if not mid or not METRIC_ID_RE.match(mid):
        raise ValueError(f"Invalid metric_id '{metric_id}': only [A-Za-z0-9_.-] are allowed.")

    if isinstance(spec, dict):
        if "value" not in spec and "raw_value" not in spec:
            raise ValueError(f"Metric '{mid}' object must contain 'value' or 'raw_value'.")
        raw_val = float(spec.get("value", spec.get("raw_value")))
        fmt = str(spec.get("format_spec") or _default_format_spec(raw_val))
        label = str(spec.get("label") or mid)
        unit = str(spec.get("unit") or "dimensionless")
        formula_desc = spec.get("formula_desc")
        source_ref = spec.get("source_ref")
        tags = spec.get("tags") if isinstance(spec.get("tags"), dict) else {}
    elif isinstance(spec, (int, float)) and not isinstance(spec, bool):
        raw_val = float(spec)
        fmt = _default_format_spec(raw_val)
        label = mid
        unit = "dimensionless"
        formula_desc = None
        source_ref = None
        tags = {}
    else:
        raise ValueError(f"Unsupported metric specification for '{mid}': {type(spec).__name__}")

    if not math.isfinite(raw_val):
        raise ValueError(f"Metric '{mid}' has non-finite value: {raw_val!r}")
    if raw_val == 0.0:
        raw_val = 0.0

    display_value = format(raw_val, fmt)
    latex_value = format_latex_value(raw_val, fmt)
    return MetricRecord(
        metric_id=mid,
        label=label,
        raw_value=raw_val,
        display_value=display_value,
        latex_value=latex_value,
        format_spec=fmt,
        unit=unit,
        formula_desc=str(formula_desc) if formula_desc is not None else None,
        source_ref=str(source_ref) if source_ref is not None else None,
        tags=normalize_canonical_value(tags),
    )


def parse_metrics_file(input_path: Path) -> tuple[dict[str, MetricRecord], dict[str, Any], str | None]:
    """Parse a flat JSON or flat CSV metrics file into (metrics, embedded_params, experiment_name)."""
    if not input_path.exists():
        raise FileNotFoundError(f"Input metrics file not found: {input_path.as_posix()}")

    suffix = input_path.suffix.lower()
    if suffix == ".json":
        payload = json.loads(input_path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("JSON input must be an object mapping metric_id -> number/dict, or {params, metrics}.")

        embedded_params: dict[str, Any] = {}
        exp_name: str | None = None
        if "metrics" in payload and isinstance(payload["metrics"], dict):
            raw_metrics = payload["metrics"]
            if isinstance(payload.get("params"), dict):
                embedded_params = payload["params"]
            if isinstance(payload.get("experiment_name"), str):
                exp_name = payload["experiment_name"]
        else:
            raw_metrics = payload

        if not raw_metrics:
            raise ValueError("JSON input contains no metrics.")
        if len(raw_metrics) > MAX_INGEST_METRICS:
            raise ValueError(f"Metric count {len(raw_metrics)} exceeds limit ({MAX_INGEST_METRICS}).")

        metrics = {k: _build_metric_record(k, v) for k, v in raw_metrics.items()}
        return metrics, embedded_params, exp_name

    if suffix == ".csv":
        with input_path.open("r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            if not reader.fieldnames:
                raise ValueError("CSV input has no header row.")
            fields = {name.strip() for name in reader.fieldnames if name}
            if "metric_id" not in fields or "value" not in fields:
                raise ValueError("CSV input must contain 'metric_id' and 'value' columns.")

            metrics: dict[str, MetricRecord] = {}
            for row in reader:
                mid = (row.get("metric_id") or "").strip()
                val_str = (row.get("value") or "").strip()
                if not mid and not val_str:
                    continue
                if len(metrics) >= MAX_INGEST_METRICS:
                    raise ValueError(f"CSV row count exceeds limit ({MAX_INGEST_METRICS}).")
                try:
                    val = float(val_str)
                except ValueError as exc:
                    raise ValueError(f"Invalid float '{val_str}' for metric '{mid}' in CSV.") from exc

                spec: dict[str, Any] = {"value": val}
                for opt_col in ("label", "unit", "format_spec", "source_ref", "formula_desc"):
                    cell = (row.get(opt_col) or "").strip()
                    if cell:
                        spec[opt_col] = cell
                metrics[mid] = _build_metric_record(mid, spec)

        if not metrics:
            raise ValueError("CSV input contains no metric rows.")
        return metrics, {}, None

    raise ValueError(f"Unsupported input format '{suffix}'. Supported formats: .json, .csv")


def record(
    metrics: dict[str, float | int | dict[str, Any]],
    *,
    params: dict[str, Any] | None = None,
    experiment_name: str = "custom_experiment",
    out_dir: str | Path = "runs",
    reproduce_cmd: str = "",
    solver_path: str | Path | None = None,
    render_artifacts: bool = True,
) -> tuple[ProvenanceRecord, Path]:
    """Record arbitrary numerical experiment metrics into provenance.json + offline artifacts.

    Returns (ProvenanceRecord, provenance_json_path).
    """
    if not metrics:
        raise ValueError("metrics must not be empty.")
    if len(metrics) > MAX_INGEST_METRICS:
        raise ValueError(f"Metric count {len(metrics)} exceeds limit ({MAX_INGEST_METRICS}).")

    metric_records = {k: _build_metric_record(k, v) for k, v in metrics.items()}
    solver = Path(solver_path) if solver_path is not None else None
    prov = build_provenance_record(
        params=params or {},
        metrics=metric_records,
        solver_path=solver,
        experiment_name=experiment_name,
        reproduce_cmd=reproduce_cmd,
    )

    out_root = Path(out_dir)
    run_dir = out_root / prov.run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    if render_artifacts:
        from expcite.render.artifacts import render_generic_artifacts

        artifact_paths = render_generic_artifacts(record=prov, run_dir=run_dir)
        for key, path in artifact_paths.items():
            register_artifact(prov, key, path, run_dir)

    prov_path = run_dir / "provenance.json"
    write_provenance(prov, prov_path)
    write_latest_pointer(out_root, prov.run_id)
    return prov, prov_path


def ingest_metrics_file(
    input_path: Path,
    *,
    params: dict[str, Any] | None = None,
    experiment_name: str | None = None,
    out_dir: str | Path = "runs",
    reproduce_cmd: str | None = None,
    render_artifacts: bool = True,
) -> tuple[ProvenanceRecord, Path]:
    """Ingest a flat JSON or CSV file and emit provenance.json + universal artifacts."""
    metric_records, embedded_params, embedded_name = parse_metrics_file(input_path)
    merged_params = dict(embedded_params)
    if params:
        merged_params.update(params)

    exp_name = experiment_name or embedded_name or input_path.stem
    repro = reproduce_cmd if reproduce_cmd is not None else f"expcite ingest {input_path.name}"

    prov = build_provenance_record(
        params=merged_params,
        metrics=metric_records,
        solver_path=None,
        experiment_name=exp_name,
        reproduce_cmd=repro,
    )

    out_root = Path(out_dir)
    run_dir = out_root / prov.run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    if render_artifacts:
        from expcite.render.artifacts import render_generic_artifacts

        artifact_paths = render_generic_artifacts(record=prov, run_dir=run_dir)
        for key, path in artifact_paths.items():
            register_artifact(prov, key, path, run_dir)

    prov_path = run_dir / "provenance.json"
    write_provenance(prov, prov_path)
    write_latest_pointer(out_root, prov.run_id)
    return prov, prov_path
