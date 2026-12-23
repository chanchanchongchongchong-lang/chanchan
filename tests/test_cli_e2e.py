"""End-to-end subprocess CLI tests for expcite."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path


def _run_cli(args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "expcite.cli", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def test_cli_run_inspect_verify_and_diff_e2e(tmp_path: Path) -> None:
    """Exercise run, inspect (POSIX & Windows paths), verify --html-out, and diff via subprocess."""
    runs_dir = tmp_path / "runs"

    # 1. Run alpha=25.0
    res_run25 = _run_cli(
        ["run", "--alpha", "25.0", "--out-dir", str(runs_dir), "--json"],
        cwd=tmp_path,
    )
    assert res_run25.returncode == 0, res_run25.stderr
    run25_payload = json.loads(res_run25.stdout)
    assert run25_payload["ok"] is True
    run25_dir = runs_dir / run25_payload["run_id"]

    latest_file = runs_dir / "LATEST"
    assert latest_file.exists()
    assert latest_file.read_text(encoding="utf-8").strip() == run25_payload["run_id"]

    prov_path = run25_dir / "provenance.json"
    html_path = run25_dir / "report.html"
    table_path = run25_dir / "table_errors.tex"
    macros_path = run25_dir / "metrics_macros.tex"
    for expected_file in (prov_path, html_path, table_path, macros_path):
        assert expected_file.exists(), f"Missing artifact: {expected_file}"

    macros_text = macros_path.read_text(encoding="utf-8")
    assert r"\expcitedef" in macros_text
    assert r"\expciteval" in macros_text
    assert r"\newcommand{\expval}" not in macros_text

    prov_text = prov_path.read_text(encoding="utf-8")
    html_text = html_path.read_text(encoding="utf-8")
    for text in (prov_text, html_text):
        assert "F:" not in text
        assert "C:" not in text
        assert not re.search(r"(?<![A-Za-z0-9_])[A-Za-z]:[\\/]", text)

    # 2. Inspect via POSIX-style and Windows-style backslash latest paths
    posix_latest = f"{runs_dir.as_posix()}/latest"
    res_inspect_posix = _run_cli(
        ["inspect", "runge.n16.lagrange_chebyshev.linf", "--run", posix_latest, "--json"],
        cwd=tmp_path,
    )
    assert res_inspect_posix.returncode == 0, res_inspect_posix.stderr
    inspect_posix = json.loads(res_inspect_posix.stdout)
    assert inspect_posix["ok"] is True
    assert inspect_posix["matches"][0]["display_value"] == "3.671e-02"

    win_latest = str(runs_dir) + r"\latest"
    res_inspect_win = _run_cli(
        ["inspect", "runge.n16.lagrange_chebyshev.linf", "--run", win_latest, "--json"],
        cwd=tmp_path,
    )
    assert res_inspect_win.returncode == 0, res_inspect_win.stderr
    inspect_win = json.loads(res_inspect_win.stdout)
    assert inspect_win["ok"] is True
    assert inspect_win["matches"][0]["display_value"] == "3.671e-02"

    # 3. Verify + --html-out produces valid audit_report.html
    draft_md = run25_dir / "draft_analysis.md"
    audit_html = tmp_path / "audit_report.html"
    res_verify = _run_cli(
        [
            "verify",
            str(draft_md),
            "--against",
            str(run25_dir),
            "--html-out",
            str(audit_html),
            "--json",
        ],
        cwd=tmp_path,
    )
    assert res_verify.returncode == 0, res_verify.stderr
    verify_payload = json.loads(res_verify.stdout)
    assert verify_payload["passed"] is True
    assert audit_html.exists()
    audit_html_text = audit_html.read_text(encoding="utf-8")
    assert "<html" in audit_html_text.lower()
    assert run25_payload["run_id"] in audit_html_text

    # 4. Run alpha=10.0 and diff between alpha=25 and alpha=10
    res_run10 = _run_cli(
        ["run", "--alpha", "10.0", "--out-dir", str(runs_dir), "--json"],
        cwd=tmp_path,
    )
    assert res_run10.returncode == 0, res_run10.stderr
    run10_payload = json.loads(res_run10.stdout)
    run10_dir = runs_dir / run10_payload["run_id"]

    res_diff = _run_cli(
        ["diff", str(run25_dir), str(run10_dir), "--json"],
        cwd=tmp_path,
    )
    assert res_diff.returncode == 0, res_diff.stderr
    diff_payload = json.loads(res_diff.stdout)
    assert diff_payload["ok"] is True
    assert diff_payload["run_a"]["alpha"] == 25.0
    assert diff_payload["run_b"]["alpha"] == 10.0
    assert diff_payload["common_metrics"] > 0
