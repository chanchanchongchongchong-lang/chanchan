"""Jinja2 rendering for LaTeX tables/macros, Markdown/LaTeX drafts, and static HTML reports."""

from __future__ import annotations

import base64
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from expcite.schemas import METHOD_LABELS, MetricRecord, ProvenanceRecord, VerifyReport

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"


def _make_standard_env() -> Environment:
    return Environment(
        loader=FileSystemLoader(str(TEMPLATES_DIR)),
        autoescape=select_autoescape(["html", "xml"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )


def _make_html_env() -> Environment:
    """Strict HTML autoescaping environment for `.html.j2` templates."""
    return Environment(
        loader=FileSystemLoader(str(TEMPLATES_DIR)),
        autoescape=True,
        trim_blocks=True,
        lstrip_blocks=True,
    )


def _make_latex_env() -> Environment:
    """Separate Jinja2 environment with custom delimiters to avoid LaTeX `{}` collisions."""
    return Environment(
        loader=FileSystemLoader(str(TEMPLATES_DIR)),
        block_start_string="((* ",
        block_end_string=" *))",
        variable_start_string="((( ",
        variable_end_string=" )))",
        comment_start_string="((#",
        comment_end_string="#))",
        autoescape=False,
        trim_blocks=True,
        lstrip_blocks=True,
    )


def _write_utf8_lf(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as f:
        f.write(text.replace("\r\n", "\n"))


def _build_runge_template_context(record: ProvenanceRecord) -> dict:
    params = record.params
    n_list = params["n_list"]
    methods = params["methods"]
    alpha = float(params["alpha"])
    domain = params["domain"]

    table_rows: list[dict] = []
    metrics_ordered: list[MetricRecord] = []

    for n in n_list:
        for idx, method in enumerate(methods):
            linf_id = f"runge.n{n}.{method}.linf"
            l2_id = f"runge.n{n}.{method}.l2"
            m_linf = record.metrics[linf_id]
            m_l2 = record.metrics[l2_id]
            metrics_ordered.extend([m_linf, m_l2])
            table_rows.append(
                {
                    "n": n,
                    "n_display": str(n) if idx == 0 else "",
                    "method": method,
                    "method_label": METHOD_LABELS.get(method, method),
                    "linf_id": linf_id,
                    "linf_display": m_linf.display_value,
                    "l2_id": l2_id,
                    "l2_display": m_l2.display_value,
                    "group_end": idx == len(methods) - 1,
                }
            )

    n_min = n_list[0]
    n_max = n_list[-1]
    n_mid = 16 if 16 in n_list else n_list[len(n_list) // 2]

    def _pick(n: int, method: str, norm: str) -> MetricRecord:
        key = f"runge.n{n}.{method}.{norm}"
        if key in record.metrics:
            return record.metrics[key]
        for _, v in record.metrics.items():
            if v.n == n and v.norm == ("L_inf" if norm == "linf" else "L_2"):
                return v
        return next(iter(record.metrics.values()))

    return {
        "record": record,
        "alpha_str": f"{alpha:g}",
        "domain_a": f"{float(domain[0]):g}",
        "domain_b": f"{float(domain[1]):g}",
        "n_min": n_min,
        "n_mid": n_mid,
        "n_max": n_max,
        "table_rows": table_rows,
        "metrics_ordered": metrics_ordered,
        "m_eq_mid": _pick(n_mid, "lagrange_equidistant", "linf"),
        "m_eq_mid_l2": _pick(n_mid, "lagrange_equidistant", "l2"),
        "m_eq_max": _pick(n_max, "lagrange_equidistant", "linf"),
        "m_cheb_mid": _pick(n_mid, "lagrange_chebyshev", "linf"),
        "m_cheb_max": _pick(n_max, "lagrange_chebyshev", "linf"),
        "m_cheb_max_l2": _pick(n_max, "lagrange_chebyshev", "l2"),
        "m_spline_max": _pick(n_max, "cubic_spline", "linf"),
        "m_pchip_max": _pick(n_max, "pchip", "linf"),
    }


def render_run_artifacts(
    record: ProvenanceRecord,
    run_dir: Path,
    figure_png_path: Path | None = None,
) -> dict[str, Path]:
    """Render LaTeX table/macros, Markdown/LaTeX drafts, and standalone interactive report.html for Runge."""
    std_env = _make_standard_env()
    tex_env = _make_latex_env()
    html_env = _make_html_env()
    ctx = _build_runge_template_context(record)

    macros_text = tex_env.get_template("metrics_macros.tex.j2").render(**ctx)
    table_text = tex_env.get_template("table_errors.tex.j2").render(**ctx)
    draft_md_text = std_env.get_template("draft_analysis.md.j2").render(**ctx)
    draft_tex_text = tex_env.get_template("draft_analysis.tex.j2").render(**ctx)

    macros_path = run_dir / "metrics_macros.tex"
    table_path = run_dir / "table_errors.tex"
    draft_md_path = run_dir / "draft_analysis.md"
    draft_tex_path = run_dir / "draft_analysis.tex"
    html_path = run_dir / "report.html"

    _write_utf8_lf(macros_path, macros_text)
    _write_utf8_lf(table_path, table_text)
    _write_utf8_lf(draft_md_path, draft_md_text)
    _write_utf8_lf(draft_tex_path, draft_tex_text)

    png_b64 = (
        base64.b64encode(figure_png_path.read_bytes()).decode("ascii")
        if (figure_png_path is not None and figure_png_path.exists())
        else ""
    )

    html_text = html_env.get_template("report.html.j2").render(
        **ctx,
        figure_png_b64=png_b64,
        provenance_data=record.model_dump(mode="json"),
        latex_table_text=table_text,
        latex_macros_text=macros_text,
    )
    _write_utf8_lf(html_path, html_text)

    return {
        "latex_macros": macros_path,
        "latex_table": table_path,
        "draft_markdown": draft_md_path,
        "draft_latex": draft_tex_path,
        "html_report": html_path,
    }


def render_generic_artifacts(
    record: ProvenanceRecord,
    run_dir: Path,
) -> dict[str, Path]:
    """Render universal LaTeX macros/table and standalone interactive report.html for any experiment."""
    tex_env = _make_latex_env()
    html_env = _make_html_env()
    metrics_ordered = list(record.metrics.values())
    ctx = {
        "record": record,
        "metrics_ordered": metrics_ordered,
    }

    macros_text = tex_env.get_template("metrics_macros.tex.j2").render(**ctx)
    table_text = tex_env.get_template("table_generic.tex.j2").render(**ctx)

    macros_path = run_dir / "metrics_macros.tex"
    table_path = run_dir / "table_metrics.tex"
    html_path = run_dir / "report.html"

    _write_utf8_lf(macros_path, macros_text)
    _write_utf8_lf(table_path, table_text)

    html_text = html_env.get_template("generic_report.html.j2").render(
        **ctx,
        provenance_data=record.model_dump(mode="json"),
        latex_table_text=table_text,
        latex_macros_text=macros_text,
    )
    _write_utf8_lf(html_path, html_text)

    return {
        "latex_macros": macros_path,
        "latex_table": table_path,
        "html_report": html_path,
    }


def render_audit_html(report: VerifyReport, source_text: str, out_path: Path) -> Path:
    """Render standalone static HTML audit diff report for `expcite verify --html-out`."""
    html_env = _make_html_env()

    severity_rank = {"ERROR": 3, "WARNING": 2, "PASS": 1}
    line_severity: dict[int, str] = {}
    for finding in report.findings:
        prev = line_severity.get(finding.line)
        if prev is None or severity_rank[finding.severity] > severity_rank[prev]:
            line_severity[finding.line] = finding.severity

    annotated_lines = [
        {
            "line_no": idx,
            "text": line,
            "severity": line_severity.get(idx),
        }
        for idx, line in enumerate(source_text.splitlines(), start=1)
    ]

    html_text = html_env.get_template("audit_report.html.j2").render(
        report=report,
        report_data=report.model_dump(mode="json"),
        annotated_lines=annotated_lines,
    )
    _write_utf8_lf(out_path, html_text)
    return out_path
