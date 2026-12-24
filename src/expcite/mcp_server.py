"""Optional stdio MCP server adapter for expcite (install with `pip install -e ".[mcp]"`).

IMPORTANT: In stdio MCP mode, stdout is reserved strictly for JSON-RPC frames.
Never print plain-text logs to stdout in this module.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from expcite.core.ingest import ingest_metrics_file
from expcite.core.provenance import (
    build_provenance_record,
    load_provenance,
    register_artifact,
    write_latest_pointer,
    write_provenance,
)
from expcite.core.runge import evaluate_run
from expcite.render.artifacts import render_audit_html, render_run_artifacts
from expcite.schemas import DEFAULT_METHODS, ExperimentConfig, ProvenanceRecord
from expcite.verify.auditor import audit_document, sync_document

# Hard resource caps to prevent DoS / memory exhaustion from untrusted MCP clients
MAX_EVAL_POINTS = 50_000
MAX_N_LIST_LEN = 12
MAX_N_VALUE = 64


class ExpciteMCPBackend:
    """Sandboxed execution backend enforcing workspace root, read-only mode, samefile, and resource caps."""

    def __init__(self, workspace_root: Path | None = None, read_only: bool = False) -> None:
        self.workspace_root = (workspace_root or Path.cwd()).resolve()
        self.read_only = bool(read_only)

    def resolve_in_workspace(self, raw_path: str | Path) -> Path:
        """Resolve a user-supplied path and verify it stays inside workspace_root."""
        p = Path(raw_path)
        candidate = p if p.is_absolute() else (self.workspace_root / p)
        resolved = candidate.resolve()
        if not resolved.is_relative_to(self.workspace_root):
            raise ValueError(
                f"Path '{raw_path}' resolves outside --workspace-root '{self.workspace_root.as_posix()}'"
            )
        return resolved

    def _require_writable(self, op_name: str) -> None:
        if self.read_only:
            raise PermissionError(f"Operation '{op_name}' is disabled because server is running in --read-only mode.")

    def _load_provenance_in_workspace(self, ref: str, out_dir: str) -> tuple[ProvenanceRecord, Path]:
        out_root = self.resolve_in_workspace(out_dir)
        ref_str = str(ref).strip()
        if ref_str.lower() == "latest":
            record, prov_path = load_provenance("latest", default_out_dir=out_root)
        else:
            ref_path = self.resolve_in_workspace(ref_str)
            record, prov_path = load_provenance(ref_path, default_out_dir=out_root)

        if not prov_path.resolve().is_relative_to(self.workspace_root):
            raise ValueError(
                f"Resolved provenance path '{prov_path.as_posix()}' escapes --workspace-root."
            )
        return record, prov_path

    def _validate_run_limits(self, n_list: list[int], eval_points: int) -> None:
        if eval_points > MAX_EVAL_POINTS:
            raise ValueError(f"eval_points={eval_points} exceeds MCP hard limit ({MAX_EVAL_POINTS}).")
        if len(n_list) > MAX_N_LIST_LEN:
            raise ValueError(f"n_list length {len(n_list)} exceeds MCP hard limit ({MAX_N_LIST_LEN}).")
        if any(n > MAX_N_VALUE for n in n_list):
            raise ValueError(f"n_list contains order > MCP hard limit ({MAX_N_VALUE}): {n_list}")

    def expcite_ingest(
        self,
        input_path: str,
        params: dict[str, Any] | None = None,
        experiment_name: str | None = None,
        out_dir: str = "runs",
    ) -> dict:
        """Ingest a flat JSON or CSV metrics file inside workspace_root into provenance.json."""
        self._require_writable("expcite_ingest")
        src = self.resolve_in_workspace(input_path)
        out_root = self.resolve_in_workspace(out_dir)
        record, prov_path = ingest_metrics_file(
            src,
            params=params,
            experiment_name=experiment_name,
            out_dir=out_root,
            render_artifacts=True,
        )
        return {
            "ok": True,
            "experiment_name": record.experiment_name,
            "run_id": record.run_id,
            "params_hash": record.params_hash,
            "provenance_path": prov_path.relative_to(self.workspace_root).as_posix(),
            "report_html": (prov_path.parent / "report.html").relative_to(self.workspace_root).as_posix(),
            "metric_count": len(record.metrics),
        }

    def expcite_run(
        self,
        alpha: float = 25.0,
        n_list: list[int] | None = None,
        eval_points: int = 2001,
        out_dir: str = "runs",
    ) -> dict:
        """Run the built-in generalized Runge benchmark and return provenance summary."""
        self._require_writable("expcite_run")
        nodes = n_list if n_list is not None else [8, 12, 16, 20]
        self._validate_run_limits(nodes, eval_points)
        out_root = self.resolve_in_workspace(out_dir)

        config = ExperimentConfig(
            alpha=alpha,
            eval_points=eval_points,
            methods=list(DEFAULT_METHODS),
            n_list=nodes,
        )
        metrics, curves = evaluate_run(config)
        solver_path = Path(__file__).resolve().parent / "core" / "runge.py"
        record = build_provenance_record(config=config, metrics=metrics, solver_path=solver_path)

        run_dir = out_root / record.run_id
        run_dir.mkdir(parents=True, exist_ok=True)

        fig_png_path: Path | None = None
        try:
            from expcite.render.plots import render_runge_figures

            fig_paths = render_runge_figures(config=config, curves=curves, run_dir=run_dir)
            for key, path in fig_paths.items():
                register_artifact(record, key, path, run_dir)
            fig_png_path = fig_paths["figure_convergence_png"]
        except ImportError:
            fig_png_path = None

        artifact_paths = render_run_artifacts(
            record=record,
            run_dir=run_dir,
            figure_png_path=fig_png_path,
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
            "provenance_path": prov_path.relative_to(self.workspace_root).as_posix(),
            "report_html": artifact_paths["html_report"].relative_to(self.workspace_root).as_posix(),
            "metric_count": len(record.metrics),
            "reproduce_cmd": record.reproduce_cmd,
        }

    def expcite_inspect(self, metric_query: str, run: str = "latest", out_dir: str = "runs") -> dict:
        """Inspect provenance metadata for metrics matching metric_query."""
        record, _ = self._load_provenance_in_workspace(run, out_dir=out_dir)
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

    def expcite_verify(
        self,
        document_path: str,
        against: str = "latest",
        strict: bool = False,
        html_out: str | None = None,
        out_dir: str = "runs",
    ) -> dict:
        """Audit a Markdown or LaTeX manuscript against provenance.json."""
        doc = self.resolve_in_workspace(document_path)
        record, prov_path = self._load_provenance_in_workspace(against, out_dir=out_dir)
        history_root = prov_path.parent.parent

        html_dest: Path | None = None
        if html_out is not None:
            self._require_writable("expcite_verify(html_out)")
            html_dest = self.resolve_in_workspace(html_out)

        report, source_text = audit_document(doc, record, strict=strict, history_root=history_root)
        if html_dest is not None:
            render_audit_html(report, source_text, html_dest)
        return report.model_dump(mode="json")

    def expcite_sync(
        self,
        document_path: str,
        output_path: str,
        against: str = "latest",
        out_dir: str = "runs",
    ) -> dict:
        """Sync mismatched anchored values and header hash to output_path (never guesses unknown IDs)."""
        self._require_writable("expcite_sync")
        src = self.resolve_in_workspace(document_path)
        dest = self.resolve_in_workspace(output_path)

        if dest.resolve() == src.resolve() or (dest.exists() and src.exists() and dest.samefile(src)):
            raise ValueError("output_path must not overwrite document_path (samefile protection).")

        record, prov_path = self._load_provenance_in_workspace(against, out_dir=out_dir)
        history_root = prov_path.parent.parent

        synced_text, updated_count, skipped_unknown = sync_document(src, record)
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("w", encoding="utf-8", newline="\n") as f:
            f.write(synced_text.replace("\r\n", "\n"))
        report, _ = audit_document(dest, record, strict=False, history_root=history_root)
        return {
            "ok": report.passed,
            "synced_output": dest.relative_to(self.workspace_root).as_posix(),
            "updated_anchors": updated_count,
            "skipped_unknown_ids": skipped_unknown,
            "audit": report.model_dump(mode="json"),
        }


def create_mcp_server(workspace_root: Path | None = None, read_only: bool = False):
    """Build and return a FastMCP server exposing expcite core tools."""
    try:
        from fastmcp import FastMCP
    except ImportError as exc:
        raise ImportError(
            "Optional dependency 'fastmcp' is required for MCP mode. "
            "Install it via: pip install -e \".[mcp]\""
        ) from exc

    backend = ExpciteMCPBackend(workspace_root=workspace_root, read_only=read_only)
    mcp = FastMCP("expcite")

    @mcp.tool
    def expcite_ingest(
        input_path: str,
        params: dict[str, Any] | None = None,
        experiment_name: str | None = None,
        out_dir: str = "runs",
    ) -> dict:
        """Ingest a flat JSON or CSV metrics file into provenance.json + offline HTML."""
        return backend.expcite_ingest(
            input_path=input_path,
            params=params,
            experiment_name=experiment_name,
            out_dir=out_dir,
        )

    @mcp.tool
    def expcite_run(
        alpha: float = 25.0,
        n_list: list[int] | None = None,
        eval_points: int = 2001,
        out_dir: str = "runs",
    ) -> dict:
        """Run the built-in generalized Runge benchmark and return provenance summary."""
        return backend.expcite_run(alpha=alpha, n_list=n_list, eval_points=eval_points, out_dir=out_dir)

    @mcp.tool
    def expcite_inspect(metric_query: str, run: str = "latest", out_dir: str = "runs") -> dict:
        """Inspect provenance metadata for metrics matching metric_query."""
        return backend.expcite_inspect(metric_query=metric_query, run=run, out_dir=out_dir)

    @mcp.tool
    def expcite_verify(
        document_path: str,
        against: str = "latest",
        strict: bool = False,
        html_out: str | None = None,
        out_dir: str = "runs",
    ) -> dict:
        """Audit a Markdown or LaTeX manuscript against provenance.json."""
        return backend.expcite_verify(
            document_path=document_path,
            against=against,
            strict=strict,
            html_out=html_out,
            out_dir=out_dir,
        )

    @mcp.tool
    def expcite_sync(
        document_path: str,
        output_path: str,
        against: str = "latest",
        out_dir: str = "runs",
    ) -> dict:
        """Sync mismatched anchored values and header hash to output_path (never guesses unknown IDs)."""
        return backend.expcite_sync(
            document_path=document_path,
            output_path=output_path,
            against=against,
            out_dir=out_dir,
        )

    return mcp


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the expcite stdio MCP server.")
    parser.add_argument(
        "--workspace-root",
        type=Path,
        default=Path.cwd(),
        help="Root directory confining all MCP file reads and writes (default: current working directory).",
    )
    parser.add_argument(
        "--read-only",
        action="store_true",
        help="Disable mutating tools (expcite_ingest, expcite_run, expcite_sync, and verify html_out).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = _parse_args(argv)
    try:
        mcp = create_mcp_server(workspace_root=args.workspace_root, read_only=args.read_only)
    except ImportError as exc:
        sys.stderr.write(f"[expcite.mcp_server] {exc}\n")
        sys.exit(1)
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
