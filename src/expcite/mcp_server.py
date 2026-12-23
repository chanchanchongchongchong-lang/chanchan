"""Optional stdio MCP server adapter for expcite (install with `pip install -e ".[mcp]"`).

IMPORTANT: In stdio MCP mode, stdout is reserved strictly for JSON-RPC frames.
Never print plain-text logs to stdout in this module.
"""

from __future__ import annotations

import sys
from pathlib import Path

from expcite.core.provenance import (
    build_provenance_record,
    load_provenance,
    register_artifact,
    write_latest_pointer,
    write_provenance,
)
from expcite.core.runge import evaluate_run
from expcite.render.artifacts import render_audit_html, render_run_artifacts
from expcite.render.plots import render_runge_figures
from expcite.schemas import DEFAULT_METHODS, ExperimentConfig
from expcite.verify.auditor import audit_document, sync_document


def create_mcp_server():
    """Build and return a FastMCP server exposing expcite core tools."""
    try:
        from fastmcp import FastMCP
    except ImportError as exc:
        raise ImportError(
            "Optional dependency 'fastmcp' is required for MCP mode. "
            "Install it via: pip install -e \".[mcp]\""
        ) from exc

    mcp = FastMCP("expcite")

    @mcp.tool
    def expcite_run(
        alpha: float = 25.0,
        n_list: list[int] | None = None,
        eval_points: int = 2001,
        out_dir: str = "runs",
    ) -> dict:
        """Run the generalized Runge benchmark and return provenance summary."""
        config = ExperimentConfig(
            alpha=alpha,
            eval_points=eval_points,
            methods=list(DEFAULT_METHODS),
            n_list=n_list or [8, 12, 16, 20],
        )
        metrics, curves = evaluate_run(config)
        solver_path = Path(__file__).resolve().parent / "core" / "runge.py"
        record = build_provenance_record(config=config, metrics=metrics, solver_path=solver_path)

        out_root = Path(out_dir)
        run_dir = out_root / record.run_id
        run_dir.mkdir(parents=True, exist_ok=True)

        fig_paths = render_runge_figures(config=config, curves=curves, run_dir=run_dir)
        for key, path in fig_paths.items():
            register_artifact(record, key, path, run_dir)

        artifact_paths = render_run_artifacts(
            record=record,
            run_dir=run_dir,
            figure_png_path=fig_paths["figure_convergence_png"],
        )
        for key, path in artifact_paths.items():
            register_artifact(record, key, path, run_dir)

        prov_path = run_dir / "provenance.json"
        write_provenance(record, prov_path)
        write_latest_pointer(out_root, record.run_id)

        return {
            "ok": True,
            "run_id": record.run_id,
            "params_hash": record.params_hash,
            "provenance_path": prov_path.as_posix(),
            "report_html": artifact_paths["html_report"].as_posix(),
            "metric_count": len(record.metrics),
            "reproduce_cmd": record.reproduce_cmd,
        }

    @mcp.tool
    def expcite_inspect(metric_query: str, run: str = "latest", out_dir: str = "runs") -> dict:
        """Inspect provenance metadata for metrics matching metric_query."""
        record, _ = load_provenance(run, default_out_dir=Path(out_dir))
        if metric_query in record.metrics:
            matches = [record.metrics[metric_query]]
        else:
            matches = [m for k, m in record.metrics.items() if metric_query in k]
        return {
            "ok": bool(matches),
            "run_id": record.run_id,
            "params_hash": record.params_hash,
            "matches": [m.model_dump(mode="json") for m in matches],
        }

    @mcp.tool
    def expcite_verify(
        document_path: str,
        against: str = "latest",
        strict: bool = False,
        html_out: str | None = None,
        out_dir: str = "runs",
    ) -> dict:
        """Audit a Markdown or LaTeX manuscript against provenance.json."""
        record, _ = load_provenance(against, default_out_dir=Path(out_dir))
        report, source_text = audit_document(Path(document_path), record, strict=strict)
        if html_out:
            render_audit_html(report, source_text, Path(html_out))
        return report.model_dump(mode="json")

    @mcp.tool
    def expcite_sync(
        document_path: str,
        output_path: str,
        against: str = "latest",
        out_dir: str = "runs",
    ) -> dict:
        """Sync mismatched anchored values and header hash to output_path (never guesses unknown IDs)."""
        record, _ = load_provenance(against, default_out_dir=Path(out_dir))
        synced_text, updated_count, skipped_unknown = sync_document(Path(document_path), record)
        dest = Path(output_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("w", encoding="utf-8", newline="\n") as f:
            f.write(synced_text.replace("\r\n", "\n"))
        report, _ = audit_document(dest, record, strict=False)
        return {
            "ok": report.passed,
            "synced_output": dest.as_posix(),
            "updated_anchors": updated_count,
            "skipped_unknown_ids": skipped_unknown,
            "audit": report.model_dump(mode="json"),
        }

    return mcp


def main() -> None:
    try:
        mcp = create_mcp_server()
    except ImportError as exc:
        sys.stderr.write(f"[expcite.mcp_server] {exc}\n")
        sys.exit(1)
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
