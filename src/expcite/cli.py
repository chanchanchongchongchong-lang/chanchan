"""Typer CLI for expcite (universal ingest + built-in demo + deterministic verify/diff)."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Optional

import typer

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
from expcite.schemas import DEFAULT_METHODS, ExperimentConfig, MethodName
from expcite.verify.auditor import audit_document, sync_document

app = typer.Typer(
    name="expcite",
    help="Universal citation-grade numerical provenance, LaTeX/HTML generation, and deterministic verification.",
    no_args_is_help=True,
)
demo_app = typer.Typer(
    name="demo",
    help="Built-in reproducible scientific demos.",
    no_args_is_help=True,
)
app.add_typer(demo_app, name="demo")


def _emit_json(payload: dict) -> None:
    """Write strict, unformatted UTF-8 JSON directly to stdout (bypassing Rich wrapping/ANSI)."""
    sys.stdout.write(json.dumps(payload, ensure_ascii=False, allow_nan=False) + "\n")
    sys.stdout.flush()


def _parse_nodes(nodes_str: str) -> list[int]:
    try:
        vals = [int(x.strip()) for x in nodes_str.split(",") if x.strip()]
    except ValueError as exc:
        raise typer.BadParameter(f"Invalid --nodes list: {nodes_str}") from exc
    if not vals:
        raise typer.BadParameter("--nodes must contain at least one integer >= 2")
    return vals


def _parse_domain(domain_str: str) -> tuple[float, float]:
    parts = [x.strip() for x in domain_str.split(",") if x.strip()]
    if len(parts) != 2:
        raise typer.BadParameter(f"Invalid --domain '{domain_str}'; expected 'a,b' e.g. '-1,1'")
    try:
        return (float(parts[0]), float(parts[1]))
    except ValueError as exc:
        raise typer.BadParameter(f"Invalid --domain '{domain_str}'") from exc


def _parse_methods(methods_str: Optional[str]) -> list[MethodName]:
    if not methods_str:
        return list(DEFAULT_METHODS)
    valid = set(DEFAULT_METHODS)
    out: list[MethodName] = []
    for item in [x.strip() for x in methods_str.split(",") if x.strip()]:
        if item not in valid:
            raise typer.BadParameter(f"Unsupported method '{item}'. Choose from: {', '.join(DEFAULT_METHODS)}")
        out.append(item)  # type: ignore[arg-type]
    return out


def _parse_kv_params(items: list[str] | None) -> dict[str, Any]:
    """Parse repeatable --param key=value CLI flags (auto-coercing JSON primitives when possible)."""
    params: dict[str, Any] = {}
    if not items:
        return params
    for raw in items:
        if "=" not in raw:
            raise typer.BadParameter(f"Invalid --param '{raw}'; expected 'key=value'.")
        k, v_str = raw.split("=", 1)
        k = k.strip()
        if not k:
            raise typer.BadParameter(f"Empty parameter key in '{raw}'.")
        v_str = v_str.strip()
        try:
            params[k] = json.loads(v_str)
        except json.JSONDecodeError:
            params[k] = v_str
    return params


def _execute_runge_run(
    *,
    alpha: float,
    nodes: str,
    domain: str,
    eval_points: int,
    methods: Optional[str],
    out_dir: Path,
    json_out: bool,
) -> None:
    try:
        config = ExperimentConfig(
            alpha=alpha,
            domain=_parse_domain(domain),
            eval_points=eval_points,
            methods=_parse_methods(methods),
            n_list=_parse_nodes(nodes),
        )
    except Exception as exc:
        if json_out:
            _emit_json({"ok": False, "error": str(exc)})
        else:
            typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=2) from exc

    metrics, curves = evaluate_run(config)
    solver_path = Path(__file__).resolve().parent / "core" / "runge.py"
    record = build_provenance_record(config=config, metrics=metrics, solver_path=solver_path)

    run_dir = out_dir / record.run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    fig_png_path: Path | None = None
    plots_rendered = False
    try:
        from expcite.render.plots import render_runge_figures

        fig_paths = render_runge_figures(config=config, curves=curves, run_dir=run_dir)
        for key, path in fig_paths.items():
            register_artifact(record, key, path, run_dir)
        fig_png_path = fig_paths["figure_convergence_png"]
        plots_rendered = True
    except ImportError:
        plots_rendered = False

    artifact_paths = render_run_artifacts(
        record=record,
        run_dir=run_dir,
        figure_png_path=fig_png_path,
    )
    for key, path in artifact_paths.items():
        register_artifact(record, key, path, run_dir)

    prov_path = run_dir / "provenance.json"
    write_provenance(record, prov_path)
    write_latest_pointer(out_dir, record.run_id)

    summary_payload = {
        "ok": True,
        "run_id": record.run_id,
        "params_hash": record.params_hash,
        "run_dir": run_dir.as_posix(),
        "provenance_path": prov_path.as_posix(),
        "report_html": artifact_paths["html_report"].as_posix(),
        "metric_count": len(record.metrics),
        "plots_rendered": plots_rendered,
        "reproduce_cmd": record.reproduce_cmd,
    }

    if json_out:
        _emit_json(summary_payload)
    else:
        typer.echo(f"[expcite] Run complete: {record.run_id} (params_hash={record.params_hash})")
        typer.echo(f"  Metrics recorded : {len(record.metrics)}")
        typer.echo(f"  Provenance JSON  : {prov_path.as_posix()}")
        typer.echo(f"  Interactive HTML : {artifact_paths['html_report'].as_posix()}")
        typer.echo(f"  LaTeX Table      : {artifact_paths['latex_table'].as_posix()}")
        if not plots_rendered:
            typer.echo("  Note             : Figures skipped (install optional extra `pip install -e \".[plot]\"`).")


@app.command("ingest")
def cmd_ingest(
    input_file: Path = typer.Argument(..., help="Path to flat JSON or flat CSV metrics file."),
    name: Optional[str] = typer.Option(None, "--name", help="Experiment name (defaults to filename stem)."),
    param: Optional[list[str]] = typer.Option(None, "--param", "-p", help="Experiment parameter key=value (repeatable)."),
    out_dir: Path = typer.Option(Path("runs"), "--out-dir", help="Parent directory for experiment run folders."),
    reproduce_cmd: Optional[str] = typer.Option(None, "--reproduce-cmd", help="Optional copyable reproduce command."),
    json_out: bool = typer.Option(False, "--json", help="Emit strict JSON only to stdout."),
) -> None:
    """Ingest arbitrary experiment metrics from a flat JSON or CSV file into provenance.json + offline HTML."""
    try:
        cli_params = _parse_kv_params(param)
        record, prov_path = ingest_metrics_file(
            input_file,
            params=cli_params,
            experiment_name=name,
            out_dir=out_dir,
            reproduce_cmd=reproduce_cmd,
            render_artifacts=True,
        )
    except Exception as exc:
        if json_out:
            _emit_json({"ok": False, "error": str(exc)})
        else:
            typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=2) from exc

    run_dir = prov_path.parent
    report_html = run_dir / "report.html"
    payload = {
        "ok": True,
        "experiment_name": record.experiment_name,
        "run_id": record.run_id,
        "params_hash": record.params_hash,
        "run_dir": run_dir.as_posix(),
        "provenance_path": prov_path.as_posix(),
        "report_html": report_html.as_posix(),
        "metric_count": len(record.metrics),
        "reproduce_cmd": record.reproduce_cmd,
    }
    if json_out:
        _emit_json(payload)
    else:
        typer.echo(
            f"[expcite] Ingest complete: {record.experiment_name} -> {record.run_id} (hash={record.params_hash})"
        )
        typer.echo(f"  Metrics recorded : {len(record.metrics)}")
        typer.echo(f"  Provenance JSON  : {prov_path.as_posix()}")
        typer.echo(f"  Interactive HTML : {report_html.as_posix()}")


@demo_app.command("runge")
def cmd_demo_runge(
    alpha: float = typer.Option(25.0, "--alpha", help="Generalized Runge steepness parameter alpha > 0."),
    nodes: str = typer.Option("8,12,16,20", "--nodes", help="Comma-separated polynomial orders n."),
    domain: str = typer.Option("-1,1", "--domain", help="Interpolation interval 'a,b'."),
    eval_points: int = typer.Option(2001, "--eval-points", help="Dense evaluation grid point count."),
    methods: Optional[str] = typer.Option(None, "--methods", help="Comma-separated interpolation methods."),
    out_dir: Path = typer.Option(Path("runs"), "--out-dir", help="Parent directory for experiment run folders."),
    json_out: bool = typer.Option(False, "--json", help="Emit machine-readable JSON only to stdout."),
) -> None:
    """Run the built-in Generalized Runge benchmark demo and emit provenance, LaTeX, and report.html."""
    _execute_runge_run(
        alpha=alpha,
        nodes=nodes,
        domain=domain,
        eval_points=eval_points,
        methods=methods,
        out_dir=out_dir,
        json_out=json_out,
    )


@app.command("run")
def cmd_run(
    alpha: float = typer.Option(25.0, "--alpha", help="Generalized Runge steepness parameter alpha > 0."),
    nodes: str = typer.Option("8,12,16,20", "--nodes", help="Comma-separated polynomial orders n."),
    domain: str = typer.Option("-1,1", "--domain", help="Interpolation interval 'a,b'."),
    eval_points: int = typer.Option(2001, "--eval-points", help="Dense evaluation grid point count."),
    methods: Optional[str] = typer.Option(None, "--methods", help="Comma-separated interpolation methods."),
    out_dir: Path = typer.Option(Path("runs"), "--out-dir", help="Parent directory for experiment run folders."),
    json_out: bool = typer.Option(False, "--json", help="Emit machine-readable JSON only to stdout."),
) -> None:
    """Backward-compatible alias for `expcite demo runge`."""
    _execute_runge_run(
        alpha=alpha,
        nodes=nodes,
        domain=domain,
        eval_points=eval_points,
        methods=methods,
        out_dir=out_dir,
        json_out=json_out,
    )


@app.command("inspect")
def cmd_inspect(
    metric_query: str = typer.Argument(..., help="Exact metric_id or prefix/substring query."),
    run: str = typer.Option("latest", "--run", help="Run directory, provenance.json path, or 'latest'."),
    out_dir: Path = typer.Option(Path("runs"), "--out-dir", help="Default runs root for 'latest'."),
    json_out: bool = typer.Option(False, "--json", help="Emit strict JSON only to stdout."),
) -> None:
    """Inspect full provenance for one or more metrics by exact ID or prefix."""
    try:
        record, _ = load_provenance(run, default_out_dir=out_dir)
    except Exception as exc:
        if json_out:
            _emit_json({"ok": False, "error": str(exc)})
        else:
            typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=2) from exc

    if metric_query in record.metrics:
        matches = [record.metrics[metric_query]]
    else:
        matches = [m for k, m in record.metrics.items() if metric_query in k]

    if not matches:
        if json_out:
            _emit_json({"ok": False, "error": f"No metric matching '{metric_query}'", "run_id": record.run_id})
        else:
            typer.echo(f"No metric matching '{metric_query}' in run {record.run_id}.", err=True)
        raise typer.Exit(code=1)

    if json_out:
        _emit_json(
            {
                "ok": True,
                "run_id": record.run_id,
                "params_hash": record.params_hash,
                "reproduce_cmd": record.reproduce_cmd,
                "matches": [m.model_dump(mode="json") for m in matches],
            }
        )
    else:
        for m in matches:
            typer.echo(f"metric_id   : {m.metric_id}")
            typer.echo(f"  display   : {m.display_value}  (raw={m.raw_value!r})")
            typer.echo(f"  latex     : {m.latex_value}")
            if m.formula_desc:
                typer.echo(f"  formula   : {m.formula_desc}")
            if m.source_ref:
                typer.echo(f"  source    : {m.source_ref}")
            typer.echo(f"  run/hash  : {record.run_id} / {record.params_hash}")


@app.command("verify")
def cmd_verify(
    document: Path = typer.Argument(..., help="Path to Markdown (.md) or LaTeX (.tex) manuscript."),
    against: str = typer.Option("latest", "--against", help="Run dir, provenance.json path, or 'latest'."),
    out_dir: Path = typer.Option(Path("runs"), "--out-dir", help="Default runs root for 'latest'."),
    strict: bool = typer.Option(False, "--strict", help="Treat UNANCHORED_NUMBER warnings as exit code 1."),
    html_out: Optional[Path] = typer.Option(None, "--html-out", help="Optional path to render static HTML audit diff."),
    sync: bool = typer.Option(False, "--sync", help="Refresh mismatched anchored values & header hash."),
    output: Optional[Path] = typer.Option(None, "--output", help="Destination file for --sync (protects original)."),
    json_out: bool = typer.Option(False, "--json", help="Emit strict JSON only to stdout."),
) -> None:
    """Verify numerical claims in a manuscript against provenance.json (with optional --sync)."""
    if not document.exists():
        if json_out:
            _emit_json({"ok": False, "error": f"Document not found: {document.as_posix()}"})
        else:
            typer.echo(f"Error: Document not found: {document.as_posix()}", err=True)
        raise typer.Exit(code=2)

    try:
        record, prov_path = load_provenance(against, default_out_dir=out_dir)
    except Exception as exc:
        if json_out:
            _emit_json({"ok": False, "error": str(exc)})
        else:
            typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=2) from exc

    history_root = prov_path.parent.parent

    if sync:
        if output is None:
            if json_out:
                _emit_json({"ok": False, "error": "--sync requires --output <dest_path> to protect the original file."})
            else:
                typer.echo("Error: --sync requires --output <dest_path> to protect the original file.", err=True)
            raise typer.Exit(code=2)

        same_target = output.resolve() == document.resolve() or (output.exists() and output.samefile(document))
        if same_target:
            err_msg = "--output must point to a different file than the source document to prevent in-place overwrite."
            if json_out:
                _emit_json({"ok": False, "error": err_msg})
            else:
                typer.echo(f"Error: {err_msg}", err=True)
            raise typer.Exit(code=2)

        synced_text, updated_count, skipped_unknown = sync_document(document, record)
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open("w", encoding="utf-8", newline="\n") as f:
            f.write(synced_text.replace("\r\n", "\n"))

        report, source_text = audit_document(output, record, strict=strict, history_root=history_root)
        if html_out is not None:
            render_audit_html(report, source_text, html_out)

        payload = {
            "ok": report.passed,
            "synced_output": output.as_posix(),
            "updated_anchors": updated_count,
            "skipped_unknown_ids": skipped_unknown,
            "audit": report.model_dump(mode="json"),
        }
        if html_out is not None:
            payload["html_report"] = html_out.as_posix()

        if json_out:
            _emit_json(payload)
        else:
            typer.echo(f"[expcite] Synced -> {output.as_posix()} (updated {updated_count} mismatched anchor(s))")
            if skipped_unknown:
                typer.echo(
                    f"  SAFETY NOTICE: Refused to guess {len(skipped_unknown)} unknown metric_id(s): "
                    + ", ".join(skipped_unknown),
                    err=True,
                )
            typer.echo(
                f"  Post-sync audit: {'PASS' if report.passed else 'FAIL'} "
                f"(errors={report.error_count}, warnings={report.warning_count})"
            )
        raise typer.Exit(code=report.exit_code)

    report, source_text = audit_document(document, record, strict=strict, history_root=history_root)
    if html_out is not None:
        render_audit_html(report, source_text, html_out)

    if json_out:
        payload = report.model_dump(mode="json")
        if html_out is not None:
            payload["html_report"] = html_out.as_posix()
        _emit_json(payload)
    else:
        status = "PASS" if report.passed else "FAIL"
        typer.echo(
            f"[expcite] Audit {status}: {report.document_path} "
            f"(anchors={report.checked_anchors}, errors={report.error_count}, warnings={report.warning_count})"
        )
        for f in report.findings:
            if f.severity != "PASS":
                typer.echo(f"  L{f.line} [{f.severity}:{f.code}] {f.message}")
                if f.matched_historical_run is not None:
                    hm = f.matched_historical_run
                    params_str = ", ".join(f"{k}={v}" for k, v in hm.params.items())
                    extra = f" (+{hm.candidate_count - 1} more)" if hm.candidate_count > 1 else ""
                    typer.echo(
                        f"    -> Historical match: run={hm.run_id} ({params_str}, hash={hm.params_hash}){extra}"
                    )
        if html_out is not None:
            typer.echo(f"  Audit HTML: {html_out.as_posix()}")

    raise typer.Exit(code=report.exit_code)


@app.command("diff")
def cmd_diff(
    run_a: str = typer.Argument(..., help="Baseline run dir or provenance.json path."),
    run_b: str = typer.Argument(..., help="Target run dir or provenance.json path."),
    out_dir: Path = typer.Option(Path("runs"), "--out-dir", help="Default runs root for 'latest'."),
    json_out: bool = typer.Option(False, "--json", help="Emit strict JSON only to stdout."),
) -> None:
    """Compare parameter and metric drift between two experiment runs."""
    try:
        rec_a, _ = load_provenance(run_a, default_out_dir=out_dir)
        rec_b, _ = load_provenance(run_b, default_out_dir=out_dir)
    except Exception as exc:
        if json_out:
            _emit_json({"ok": False, "error": str(exc)})
        else:
            typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=2) from exc

    common_ids = sorted(set(rec_a.metrics) & set(rec_b.metrics))
    diffs: list[dict] = []
    for mid in common_ids:
        va = rec_a.metrics[mid].raw_value
        vb = rec_b.metrics[mid].raw_value
        delta = vb - va
        ratio = (vb / va) if va != 0.0 else None
        diffs.append(
            {
                "metric_id": mid,
                "value_a": va,
                "display_a": rec_a.metrics[mid].display_value,
                "value_b": vb,
                "display_b": rec_b.metrics[mid].display_value,
                "delta": delta,
                "ratio_b_over_a": ratio,
            }
        )

    run_a_meta: dict[str, Any] = {
        "run_id": rec_a.run_id,
        "params_hash": rec_a.params_hash,
        "params": rec_a.params,
    }
    if "alpha" in rec_a.params:
        run_a_meta["alpha"] = rec_a.params["alpha"]

    run_b_meta: dict[str, Any] = {
        "run_id": rec_b.run_id,
        "params_hash": rec_b.params_hash,
        "params": rec_b.params,
    }
    if "alpha" in rec_b.params:
        run_b_meta["alpha"] = rec_b.params["alpha"]

    payload = {
        "ok": True,
        "run_a": run_a_meta,
        "run_b": run_b_meta,
        "common_metrics": len(diffs),
        "diffs": diffs,
    }

    if json_out:
        _emit_json(payload)
    else:
        typer.echo(
            f"[expcite] Diff: {rec_a.run_id} (hash={rec_a.params_hash}) "
            f"-> {rec_b.run_id} (hash={rec_b.params_hash})"
        )
        for item in diffs:
            r_str = f"{item['ratio_b_over_a']:.3f}x" if item["ratio_b_over_a"] is not None else "n/a"
            typer.echo(f"  {item['metric_id']:<38} {item['display_a']} -> {item['display_b']} ({r_str})")


if __name__ == "__main__":
    app()
