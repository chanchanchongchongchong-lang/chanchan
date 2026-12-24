"""Security boundary tests for expcite MCP backend (workspace root, read-only, samefile, resource caps)."""

from __future__ import annotations

from pathlib import Path

import pytest

from expcite.mcp_server import (
    MAX_EVAL_POINTS,
    MAX_N_LIST_LEN,
    MAX_N_VALUE,
    ExpciteMCPBackend,
)


def test_mcp_workspace_root_blocks_escape(tmp_path: Path) -> None:
    """Paths escaping --workspace-root must be rejected."""
    ws = tmp_path / "workspace"
    ws.mkdir()
    outside = tmp_path / "outside.md"
    outside.write_text("secret 1.234e-02\n", encoding="utf-8")

    backend = ExpciteMCPBackend(workspace_root=ws, read_only=False)
    with pytest.raises(ValueError, match="outside --workspace-root"):
        backend.resolve_in_workspace("../outside.md")
    with pytest.raises(ValueError, match="outside --workspace-root"):
        backend.resolve_in_workspace(str(outside))


def test_mcp_read_only_blocks_mutations_and_allows_reads(tmp_path: Path) -> None:
    """--read-only blocks run, sync, and verify(html_out), while allowing inspect and verify."""
    ws = tmp_path / "workspace"
    ws.mkdir()

    rw = ExpciteMCPBackend(workspace_root=ws, read_only=False)
    run_res = rw.expcite_run(alpha=25.0, n_list=[8, 16], eval_points=2001, out_dir="runs")
    assert run_res["ok"] is True

    draft = ws / "draft.md"
    draft.write_text(
        "Error is 3.671e-02<!--@expcite:runge.n16.lagrange_chebyshev.linf-->.\n",
        encoding="utf-8",
    )

    ro = ExpciteMCPBackend(workspace_root=ws, read_only=True)
    with pytest.raises(PermissionError, match="--read-only"):
        ro.expcite_run(alpha=10.0)
    with pytest.raises(PermissionError, match="--read-only"):
        ro.expcite_sync("draft.md", "synced.md")
    with pytest.raises(PermissionError, match="--read-only"):
        ro.expcite_verify("draft.md", html_out="audit.html")

    inspect_res = ro.expcite_inspect("runge.n16.lagrange_chebyshev.linf")
    assert inspect_res["ok"] is True
    verify_res = ro.expcite_verify("draft.md")
    assert verify_res["passed"] is True


def test_mcp_sync_blocks_samefile_overwrite(tmp_path: Path) -> None:
    """expcite_sync must refuse to overwrite the source document in-place."""
    ws = tmp_path / "workspace"
    ws.mkdir()
    backend = ExpciteMCPBackend(workspace_root=ws, read_only=False)
    backend.expcite_run(alpha=25.0, n_list=[8, 16], eval_points=201, out_dir="runs")

    draft = ws / "draft.md"
    draft.write_text(
        "Error is 3.672e-02<!--@expcite:runge.n16.lagrange_chebyshev.linf-->.\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="samefile"):
        backend.expcite_sync("draft.md", "draft.md")
    with pytest.raises(ValueError, match="samefile"):
        backend.expcite_sync("draft.md", "./draft.md")


def test_mcp_run_enforces_resource_caps(tmp_path: Path) -> None:
    """expcite_run enforces hard upper bounds on eval_points, len(n_list), and max(n_list)."""
    ws = tmp_path / "workspace"
    ws.mkdir()
    backend = ExpciteMCPBackend(workspace_root=ws, read_only=False)

    with pytest.raises(ValueError, match="eval_points"):
        backend.expcite_run(eval_points=MAX_EVAL_POINTS + 1)
    with pytest.raises(ValueError, match="n_list length"):
        backend.expcite_run(n_list=list(range(2, 2 + MAX_N_LIST_LEN + 1)))
    with pytest.raises(ValueError, match="MCP hard limit"):
        backend.expcite_run(n_list=[8, MAX_N_VALUE + 1])
