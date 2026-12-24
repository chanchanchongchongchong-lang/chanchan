"""Tests for V1.2 universal ingestion, Python record() SDK, demo runge, and V1.1.1 security polish."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

import expcite
from expcite.core.provenance import build_provenance_record, write_provenance
from expcite.mcp_server import ExpciteMCPBackend
from expcite.schemas import ExperimentConfig, MetricRecord, compute_params_hash
from expcite.verify.auditor import audit_document, check_half_ulp

REPO_ROOT = Path(__file__).resolve().parent.parent
AI_EVAL_DIR = REPO_ROOT / "examples" / "ai_eval"


def _run_cli(args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "expcite.cli", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def test_python_record_sdk_and_verify_roundtrip(tmp_path: Path) -> None:
    """3-line expcite.record() SDK emits provenance.json + generic report.html and verifies a draft."""
    runs_dir = tmp_path / "runs"
    rec, prov_path = expcite.record(
        {"rag.accuracy": 0.9134, "rag.f1": {"value": 0.8926, "label": "Token F1", "format_spec": ".4f"}},
        params={"top_k": 5, "reranker": "bge-v2"},
        experiment_name="rag_sdk_test",
        out_dir=runs_dir,
    )
    assert prov_path.exists()
    report_html = prov_path.parent / "report.html"
    assert report_html.exists()
    html_text = report_html.read_text(encoding="utf-8")
    assert "Content-Security-Policy" in html_text
    assert ".innerHTML" not in html_text
    assert rec.experiment_name == "rag_sdk_test"
    assert rec.params["top_k"] == 5

    draft = tmp_path / "draft.md"
    draft.write_text(
        "Accuracy is 0.91<!--@expcite:rag.accuracy--> and F1 is 0.8926<!--@expcite:rag.f1-->.\n",
        encoding="utf-8",
    )
    report, _ = audit_document(draft, rec, strict=True)
    assert report.passed is True
    assert report.checked_anchors == 2


def test_cli_ingest_json_csv_and_historical_rag_lookup(tmp_path: Path) -> None:
    """expcite ingest works on flat JSON & CSV and reverse-lookup attributes stale RAG F1 to v1 run."""
    runs_dir = tmp_path / "runs"

    res_v1 = _run_cli(
        ["ingest", str(AI_EVAL_DIR / "rag_v1_metrics.json"), "--out-dir", str(runs_dir), "--json"],
        cwd=tmp_path,
    )
    assert res_v1.returncode == 0, res_v1.stderr
    v1_payload = json.loads(res_v1.stdout)
    assert v1_payload["ok"] is True

    res_v2 = _run_cli(
        ["ingest", str(AI_EVAL_DIR / "rag_v2_metrics.json"), "--out-dir", str(runs_dir), "--json"],
        cwd=tmp_path,
    )
    assert res_v2.returncode == 0, res_v2.stderr
    v2_payload = json.loads(res_v2.stdout)
    assert v2_payload["ok"] is True

    res_verify = _run_cli(
        [
            "verify",
            str(AI_EVAL_DIR / "rag_eval_draft.md"),
            "--against",
            v2_payload["provenance_path"],
            "--json",
        ],
        cwd=tmp_path,
    )
    assert res_verify.returncode == 1
    verify_data = json.loads(res_verify.stdout)
    f1_finding = next(f for f in verify_data["findings"] if f["metric_id"] == "rag.f1")
    assert f1_finding["code"] == "VALUE_MISMATCH"
    assert f1_finding["matched_historical_run"] is not None
    assert f1_finding["matched_historical_run"]["run_id"] == v1_payload["run_id"]
    assert f1_finding["matched_historical_run"]["params"]["top_k"] == 3
    assert f1_finding["matched_historical_run"]["params"]["reranker"] == "none"

    # Also test CSV ingestion with --param flags
    res_csv = _run_cli(
        [
            "ingest",
            str(AI_EVAL_DIR / "rag_v2_metrics.csv"),
            "--name",
            "rag_csv_run",
            "--param",
            "top_k=5",
            "--param",
            "reranker=bge-v2",
            "--out-dir",
            str(runs_dir),
            "--json",
        ],
        cwd=tmp_path,
    )
    assert res_csv.returncode == 0, res_csv.stderr
    csv_payload = json.loads(res_csv.stdout)
    assert csv_payload["ok"] is True
    assert csv_payload["metric_count"] == 4


def test_cli_demo_runge_command(tmp_path: Path) -> None:
    """expcite demo runge produces the same canonical benchmark provenance as the run alias."""
    runs_dir = tmp_path / "runs"
    res = _run_cli(
        ["demo", "runge", "--alpha", "25.0", "--nodes", "8,16", "--eval-points", "201", "--out-dir", str(runs_dir), "--json"],
        cwd=tmp_path,
    )
    assert res.returncode == 0, res.stderr
    payload = json.loads(res.stdout)
    assert payload["ok"] is True
    assert payload["metric_count"] == 16


def test_negative_zero_params_hash_normalization() -> None:
    """-0.0 and +0.0 must hash identically in both ExperimentConfig and generic compute_params_hash."""
    cfg_pos = ExperimentConfig(domain=(-1.0, 0.0))
    cfg_neg = ExperimentConfig(domain=(-1.0, -0.0))
    assert cfg_pos.compute_params_hash() == cfg_neg.compute_params_hash()
    assert compute_params_hash({"offset": -0.0, "nested": [-0.0]}) == compute_params_hash(
        {"offset": 0.0, "nested": [0.0]}
    )


@pytest.mark.parametrize(
    ("reported", "raw_val", "expected_pass"),
    [
        ("0", 0.49, False),
        ("0", -0.49, False),
        ("0.0", -0.049, False),
        ("0.00", 0.0049, False),
        ("0.01", -0.01, False),
        ("-0.000", 0.0, True),
        ("0.000", 1e-15, True),
    ],
)
def test_zero_collapse_and_sign_flip_rejected(reported: str, raw_val: float, expected_pass: bool) -> None:
    """Non-zero values must not silently collapse to zero or flip sign."""
    passed, _, _ = check_half_ulp(reported, raw_val)
    assert passed is expected_pass


def test_malformed_meta_emits_invalid_meta_error(tmp_path: Path) -> None:
    """Corrupted @expcite-meta JSON must fail with INVALID_META instead of silently returning None."""
    rec, _ = expcite.record({"m.acc": 0.9}, out_dir=tmp_path / "runs", render_artifacts=False)
    doc = tmp_path / "bad_meta.md"
    doc.write_text(
        '<!-- @expcite-meta: {"params_hash": broken_json} -->\n'
        "Accuracy is 0.90<!--@expcite:m.acc-->.\n",
        encoding="utf-8",
    )
    report, _ = audit_document(doc, rec, strict=False)
    assert report.passed is False
    assert any(f.code == "INVALID_META" and f.severity == "ERROR" for f in report.findings)


def test_tex_url_verb_masking_and_dangling_expciteval(tmp_path: Path) -> None:
    """\\url{...%20...} and \\verb|50%| must not swallow trailing numbers; dangling \\expciteval fails."""
    rec, _ = expcite.record({"m.acc": 0.9134}, out_dir=tmp_path / "runs", render_artifacts=False)
    tex = tmp_path / "paper.tex"
    tex.write_text(
        (
            "See \\url{https://example.com/a%20b} and \\verb|50%| where loss was 1.482e-03.\n"
            "Valid macro \\expciteval{m.acc} and dangling \\expciteval{m.missing_id}.\n"
        ),
        encoding="utf-8",
    )
    report, _ = audit_document(tex, rec, strict=True)
    assert report.passed is False
    codes = [(f.code, f.reported_text) for f in report.findings]
    assert ("UNANCHORED_NUMBER", "1.482e-03") in codes
    assert ("UNKNOWN_METRIC_ID", r"\expciteval{m.missing_id}") in codes


def test_historical_collision_candidate_count(tmp_path: Path) -> None:
    """When two historical runs both match a stale claim within Half-ULP, candidate_count reports 2."""
    runs_root = tmp_path / "runs"
    for idx, (val, run_id, ts) in enumerate(
        [
            (0.8421, "20261224T010000Z_aaa111", "2026-12-24T01:00:00Z"),
            (0.8422, "20261224T020000Z_bbb222", "2026-12-24T02:00:00Z"),
        ]
    ):
        rec = build_provenance_record(
            params={"trial": idx},
            metrics={
                "rag.f1": MetricRecord(
                    metric_id="rag.f1",
                    label="F1",
                    raw_value=val,
                    display_value=f"{val:.4f}",
                    latex_value=f"{val:.4f}",
                )
            },
            run_id=run_id,
            created_at_utc=ts,
        )
        write_provenance(rec, runs_root / run_id / "provenance.json")

    cur = build_provenance_record(
        params={"trial": 2},
        metrics={
            "rag.f1": MetricRecord(
                metric_id="rag.f1",
                label="F1",
                raw_value=0.9100,
                display_value="0.9100",
                latex_value="0.9100",
            )
        },
        run_id="20261224T030000Z_ccc333",
        created_at_utc="2026-12-24T03:00:00Z",
    )
    write_provenance(cur, runs_root / cur.run_id / "provenance.json")

    doc = tmp_path / "draft.md"
    doc.write_text("F1 is 0.842<!--@expcite:rag.f1-->.\n", encoding="utf-8")
    report, _ = audit_document(doc, cur, history_root=runs_root)
    f = next(item for item in report.findings if item.code == "VALUE_MISMATCH")
    assert f.matched_historical_run is not None
    assert f.matched_historical_run.run_id == "20261224T020000Z_bbb222"
    assert f.matched_historical_run.candidate_count == 2
    assert "+1 other matching historical run(s)" in f.message


def test_mcp_ingest_respects_workspace_and_read_only(tmp_path: Path) -> None:
    """MCP expcite_ingest enforces --workspace-root and --read-only."""
    ws = tmp_path / "ws"
    ws.mkdir()
    metrics_file = ws / "m.json"
    metrics_file.write_text(json.dumps({"acc": 0.95}), encoding="utf-8")

    ro = ExpciteMCPBackend(workspace_root=ws, read_only=True)
    with pytest.raises(PermissionError, match="--read-only"):
        ro.expcite_ingest("m.json")

    rw = ExpciteMCPBackend(workspace_root=ws, read_only=False)
    with pytest.raises(ValueError, match="outside --workspace-root"):
        rw.expcite_ingest("../outside.json")

    res = rw.expcite_ingest("m.json", params={"epoch": 10}, experiment_name="cls_test")
    assert res["ok"] is True
    assert res["metric_count"] == 1
