"""Tests for deterministic manuscript auditing, masking, and --sync behavior."""

from __future__ import annotations

import json
from pathlib import Path

from expcite.core.provenance import build_provenance_record
from expcite.core.runge import evaluate_run
from expcite.schemas import ExperimentConfig, ProvenanceRecord
from expcite.verify.auditor import audit_document, sync_document

REPO_ROOT = Path(__file__).resolve().parent.parent
EXAMPLES_DIR = REPO_ROOT / "examples"
SOLVER_PATH = REPO_ROOT / "src" / "expcite" / "core" / "runge.py"


def _make_record(alpha: float = 25.0) -> ProvenanceRecord:
    config = ExperimentConfig(alpha=alpha)
    metrics, _ = evaluate_run(config)
    return build_provenance_record(
        config=config,
        metrics=metrics,
        solver_path=SOLVER_PATH,
        run_id="20261223T120000Z_test00",
        created_at_utc="2026-12-23T12:00:00Z",
    )


def test_audit_tampered_draft_findings(tmp_path: Path) -> None:
    """Auditing tampered_draft.md detects STALE_RUN, 3x VALUE_MISMATCH, 1x UNANCHORED_NUMBER, and 0.037 PASS."""
    record = _make_record(alpha=25.0)
    draft_copy = tmp_path / "tampered_draft.md"
    draft_copy.write_text(
        (EXAMPLES_DIR / "tampered_draft.md").read_text(encoding="utf-8"),
        encoding="utf-8",
        newline="\n",
    )

    report, _ = audit_document(draft_copy, record, strict=False)
    assert report.exit_code == 1
    assert not report.passed

    by_code: dict[str, list] = {}
    for finding in report.findings:
        by_code.setdefault(finding.code, []).append(finding)

    assert len(by_code.get("STALE_RUN", [])) == 1
    assert len(by_code.get("VALUE_MISMATCH", [])) == 3
    assert len(by_code.get("UNANCHORED_NUMBER", [])) == 1
    assert by_code["UNANCHORED_NUMBER"][0].severity == "WARNING"
    assert len(by_code.get("PASS", [])) == 1
    assert by_code["PASS"][0].reported_text == "0.037"


def test_sync_tampered_draft_preserves_valid_and_updates_mismatches(tmp_path: Path) -> None:
    """sync_document keeps valid 0.037, updates 3 mismatched anchors and header, and passes non-strict audit."""
    record = _make_record(alpha=25.0)
    draft_copy = tmp_path / "tampered_draft.md"
    draft_copy.write_text(
        (EXAMPLES_DIR / "tampered_draft.md").read_text(encoding="utf-8"),
        encoding="utf-8",
        newline="\n",
    )

    synced_text, updated_count, skipped_unknown = sync_document(draft_copy, record)
    assert updated_count == 3
    assert skipped_unknown == []
    assert "0.037<!--@expcite:runge.n16.lagrange_chebyshev.linf-->" in synced_text
    assert f'"params_hash": "{record.params_hash}"' in synced_text

    synced_path = tmp_path / "synced_draft.md"
    synced_path.write_text(synced_text, encoding="utf-8", newline="\n")

    re_report, _ = audit_document(synced_path, record, strict=False)
    assert re_report.exit_code == 0
    assert re_report.passed
    assert re_report.error_count == 0
    assert re_report.warning_count == 1

    strict_report, _ = audit_document(synced_path, record, strict=True)
    assert strict_report.exit_code == 1
    assert not strict_report.passed


def test_broken_id_draft_error_and_safe_sync(tmp_path: Path) -> None:
    """Unknown metric_id fails with UNKNOWN_METRIC_ID and sync_document never guesses or alters it."""
    record = _make_record(alpha=25.0)
    broken_copy = tmp_path / "broken_id_draft.md"
    broken_copy.write_text(
        (EXAMPLES_DIR / "broken_id_draft.md").read_text(encoding="utf-8"),
        encoding="utf-8",
        newline="\n",
    )

    report, _ = audit_document(broken_copy, record, strict=False)
    assert report.exit_code == 1
    assert any(f.code == "UNKNOWN_METRIC_ID" and f.severity == "ERROR" for f in report.findings)

    synced_text, updated_count, skipped_unknown = sync_document(broken_copy, record)
    assert updated_count == 0
    assert "runge.n16.chebyshev_typo.linf" in skipped_unknown
    assert "1.234e-02<!--@expcite:runge.n16.chebyshev_typo.linf-->" in synced_text


def test_freeform_draft_without_meta_header_has_no_stale_run(tmp_path: Path) -> None:
    """A draft without @expcite-meta header must not emit STALE_RUN."""
    record = _make_record(alpha=25.0)
    doc = tmp_path / "freeform.md"
    doc.write_text(
        "# Freeform Notes\n\nChebyshev error is 3.671e-02<!--@expcite:runge.n16.lagrange_chebyshev.linf-->.\n",
        encoding="utf-8",
        newline="\n",
    )

    report, _ = audit_document(doc, record, strict=True)
    assert report.exit_code == 0
    assert report.document_params_hash is None
    assert not any(f.code == "STALE_RUN" for f in report.findings)


def test_latex_draft_verify_and_sync_preserves_formatting(tmp_path: Path) -> None:
    """Verify catches LaTeX anchor mismatch and sync_document preserves $...$ and \\times 10^{...} style."""
    record = _make_record(alpha=25.0)
    stale_meta = json.dumps({"run_id": "20261223T000000Z_stale0", "params_hash": "000000000000"})
    tex_doc = tmp_path / "paper.tex"
    tex_doc.write_text(
        (
            f"% @expcite-meta: {stale_meta}\n"
            "\\section{Results}\n"
            "Error at $n=16$ is \\expcite{runge.n16.lagrange_chebyshev.linf}{$3.672 \\times 10^{-2}$}.\n"
        ),
        encoding="utf-8",
        newline="\n",
    )

    report, _ = audit_document(tex_doc, record, strict=True)
    assert report.exit_code == 1
    codes = {f.code for f in report.findings}
    assert "STALE_RUN" in codes
    assert "VALUE_MISMATCH" in codes

    synced_text, updated_count, skipped = sync_document(tex_doc, record)
    assert updated_count == 1
    assert skipped == []
    assert r"\expcite{runge.n16.lagrange_chebyshev.linf}{$3.671 \times 10^{-2}$}" in synced_text
    assert f"% @expcite-meta:" in synced_text
    assert f'"params_hash": "{record.params_hash}"' in synced_text

    synced_tex = tmp_path / "paper_synced.tex"
    synced_tex.write_text(synced_text, encoding="utf-8", newline="\n")
    re_report, _ = audit_document(synced_tex, record, strict=True)
    assert re_report.exit_code == 0


def test_masking_ignores_comments_code_labels_and_config_params(tmp_path: Path) -> None:
    """Comments, fenced/inline code, \\label{}, and config parameters must not trigger UNANCHORED_NUMBER."""
    record = _make_record(alpha=25.0)
    doc = tmp_path / "masked.md"
    doc.write_text(
        (
            "# Masking Check\n\n"
            "<!-- HTML comment with 9.999e-01 and 12.345 -->\n"
            "% LaTeX comment with 8.888e-02\n\n"
            "Inline code `1.111e-03` and label \\label{sec:runge_2.5}.\n\n"
            "```python\n"
            "alpha = 25.0\n"
            "bogus = 7.777e-04\n"
            "```\n\n"
            "We test alpha = 25.0 with n = 16 on the interval [-1.0, 1.0].\n"
            "Anchored result: 3.671e-02<!--@expcite:runge.n16.lagrange_chebyshev.linf-->.\n"
        ),
        encoding="utf-8",
        newline="\n",
    )

    report, _ = audit_document(doc, record, strict=True)
    assert report.exit_code == 0
    assert report.warning_count == 0
    assert not any(f.code == "UNANCHORED_NUMBER" for f in report.findings)
