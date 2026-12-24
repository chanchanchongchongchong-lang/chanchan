"""Cross-platform provenance recording, hashing, and runs/LATEST pointer helpers."""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import platform
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from expcite.schemas import (
    ArtifactInfo,
    EnvironmentInfo,
    ExperimentConfig,
    MetricRecord,
    ProvenanceRecord,
    compute_params_hash,
    normalize_canonical_value,
)


def _optional_pkg_version(name: str) -> str | None:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def hash_text_file_lf(path: Path) -> str:
    """Compute SHA-256 over a text file after normalizing CRLF to LF."""
    raw = path.read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(raw).hexdigest()


def hash_file_bytes(path: Path) -> str:
    """Compute SHA-256 over exact file bytes."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _detect_git_info(cwd: Path) -> tuple[str | None, bool | None]:
    try:
        commit_proc = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=3,
            check=False,
        )
        if commit_proc.returncode != 0:
            return None, None
        commit = commit_proc.stdout.strip() or None

        dirty_proc = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=3,
            check=False,
        )
        dirty = bool(dirty_proc.stdout.strip()) if dirty_proc.returncode == 0 else None
        return commit, dirty
    except Exception:
        return None, None


def collect_environment_info(solver_path: Path | None = None) -> EnvironmentInfo:
    """Collect runtime versions, git fingerprint (if available), and optional solver LF hash."""
    git_cwd = solver_path.parent if (solver_path is not None and solver_path.exists()) else Path.cwd()
    git_commit, git_dirty = _detect_git_info(git_cwd)
    solver_sha = hash_text_file_lf(solver_path) if (solver_path is not None and solver_path.is_file()) else None
    return EnvironmentInfo(
        python=platform.python_version(),
        numpy=_optional_pkg_version("numpy"),
        scipy=_optional_pkg_version("scipy"),
        git_commit=git_commit,
        git_dirty=git_dirty,
        solver_file_sha256=solver_sha,
    )


def make_run_id(params_hash: str, now_utc: datetime | None = None) -> tuple[str, str]:
    """Return (run_id, created_at_utc_iso)."""
    dt = now_utc or datetime.now(timezone.utc)
    ts_compact = dt.strftime("%Y%m%dT%H%M%SZ")
    ts_iso = dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    return f"{ts_compact}_{params_hash[:6]}", ts_iso


def build_provenance_record(
    config: ExperimentConfig | dict[str, Any] | None = None,
    metrics: dict[str, MetricRecord] | None = None,
    solver_path: Path | None = None,
    run_id: str | None = None,
    created_at_utc: str | None = None,
    *,
    params: dict[str, Any] | None = None,
    experiment_name: str | None = None,
    reproduce_cmd: str | None = None,
) -> ProvenanceRecord:
    """Construct a ProvenanceRecord from either a Runge ExperimentConfig or generic params dict."""
    if isinstance(config, ExperimentConfig):
        params_dict = config.canonical_dict()
        exp_name = experiment_name or "generalized_runge_interpolation"
        repro = reproduce_cmd if reproduce_cmd is not None else config.build_reproduce_cmd()
    else:
        raw_params = params if params is not None else (config if isinstance(config, dict) else {})
        params_dict = normalize_canonical_value(raw_params)
        exp_name = experiment_name or "custom_experiment"
        repro = reproduce_cmd or ""

    params_hash = compute_params_hash(params_dict)
    if run_id is None or created_at_utc is None:
        gen_id, gen_iso = make_run_id(params_hash)
        run_id = run_id or gen_id
        created_at_utc = created_at_utc or gen_iso

    env = collect_environment_info(solver_path)
    return ProvenanceRecord(
        run_id=run_id,
        created_at_utc=created_at_utc,
        experiment_name=exp_name,
        params=params_dict,
        params_hash=params_hash,
        environment=env,
        reproduce_cmd=repro,
        artifacts={},
        metrics=metrics or {},
    )


def register_artifact(record: ProvenanceRecord, key: str, artifact_path: Path, run_dir: Path) -> None:
    """Attach an artifact using its run-dir-relative POSIX path and SHA-256 digest."""
    rel_posix = artifact_path.relative_to(run_dir).as_posix()
    record.artifacts[key] = ArtifactInfo(
        path=rel_posix,
        sha256=hash_file_bytes(artifact_path),
    )


def write_provenance(record: ProvenanceRecord, dest_path: Path) -> None:
    """Write provenance.json atomically in UTF-8 with LF newlines (strict allow_nan=False)."""
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest_path.with_suffix(".json.tmp")
    content = json.dumps(record.model_dump(mode="json"), indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    with tmp_path.open("w", encoding="utf-8", newline="\n") as f:
        f.write(content)
    tmp_path.replace(dest_path)


def write_latest_pointer(out_dir: Path, run_id: str) -> Path:
    """Write plain-text LATEST pointer file (cross-platform replacement for symlinks)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    pointer = out_dir / "LATEST"
    with pointer.open("w", encoding="utf-8", newline="\n") as f:
        f.write(run_id.strip() + "\n")
    return pointer


def resolve_provenance_path(ref: str | Path, default_out_dir: Path = Path("runs")) -> Path:
    """Resolve a run reference (supporting Windows/POSIX `latest` pointers) to provenance.json."""
    ref_str = str(ref).strip()
    if ref_str.lower() == "latest":
        latest_file = default_out_dir / "LATEST"
        if not latest_file.exists():
            raise FileNotFoundError(f"No LATEST pointer found at {latest_file.as_posix()}")
        run_id = latest_file.read_text(encoding="utf-8").strip()
        return default_out_dir / run_id / "provenance.json"

    p = Path(ref_str)
    # Normalize Windows-style backslashes on POSIX when verbatim path does not exist.
    if not p.exists() and "\\" in ref_str:
        p = Path(ref_str.replace("\\", "/"))
    # On case-insensitive filesystems (Windows/macOS), `runs/latest` matches the `runs/LATEST` pointer file.
    if p.name.lower() == "latest" and p.is_file():
        run_id = p.read_text(encoding="utf-8").strip()
        return p.parent / run_id / "provenance.json"

    parts = p.parts
    lower_parts = [part.lower() for part in parts]
    if "latest" in lower_parts and not (p.is_dir() and (p / "provenance.json").exists()):
        idx = lower_parts.index("latest")
        base_dir = Path(*parts[:idx]) if idx > 0 else default_out_dir
        latest_file = base_dir / "LATEST"
        if not latest_file.exists():
            raise FileNotFoundError(f"No LATEST pointer found at {latest_file.as_posix()}")
        run_id = latest_file.read_text(encoding="utf-8").strip()
        tail = parts[idx + 1 :]
        resolved = base_dir / run_id
        for seg in tail:
            resolved = resolved / seg
        if resolved.is_dir():
            return resolved / "provenance.json"
        return resolved

    if p.is_dir():
        return p / "provenance.json"
    return p


def load_provenance(ref: str | Path, default_out_dir: Path = Path("runs")) -> tuple[ProvenanceRecord, Path]:
    """Load and validate a ProvenanceRecord from a run directory, pointer, or JSON file."""
    prov_path = resolve_provenance_path(ref, default_out_dir=default_out_dir)
    if not prov_path.exists():
        raise FileNotFoundError(f"Provenance file not found: {prov_path.as_posix()}")
    data = json.loads(prov_path.read_text(encoding="utf-8"))
    return ProvenanceRecord.model_validate(data), prov_path
