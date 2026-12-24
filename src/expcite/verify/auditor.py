"""Deterministic manuscript auditor with Half-ULP matching, masking, history reverse-lookup, and safe --sync."""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from expcite.schemas import HistoricalMatch, MetricRecord, ProvenanceRecord, VerifyFinding, VerifyReport

MAX_HISTORY_SCAN = 50
ZERO_COLLAPSE_EPS = Decimal("1e-12")

# Header metadata patterns
MD_META_RE = re.compile(r"<!--\s*@expcite-meta:\s*(\{.*?\})\s*-->")
TEX_META_RE = re.compile(r"(?m)^[ \t]*%\s*@expcite-meta:\s*(\{.*?\})[ \t]*$")

# Inline anchor patterns
MD_ANCHOR_RE = re.compile(
    r"(?P<val>\$?[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+|\s*(?:\\times|\\cdot|×)\s*10\^\{?[+-]?\d+\}?)?\$?)"
    r"\s*<!--\s*@expcite:(?P<id>[A-Za-z0-9_.-]+)\s*-->"
)
TEX_ANCHOR_RE = re.compile(
    r"\\expcite\{(?P<id>[A-Za-z0-9_.-]+)\}\{(?P<val>(?:[^{}]|\{[^{}]*\})+)\}"
)
TEX_MACRO_VAL_RE = re.compile(r"\\expciteval\{(?P<id>[A-Za-z0-9_.-]+)\}")

# Scientific notation normalization regex (LaTeX \times / \cdot / Unicode ×)
LATEX_SCI_RE = re.compile(
    r"^(?P<mant>[+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*(?:\\times|\\cdot|×)\s*10\^\{?(?P<exp>[+-]?\d+)\}?$"
)

# Masking patterns applied BEFORE scanning for UNANCHORED_NUMBER
COMMON_MASK_PATTERNS = [
    re.compile(r"```[\s\S]*?```"),  # fenced code blocks
    re.compile(r"`[^`\n]+`"),  # inline code
    re.compile(r"<!--[\s\S]*?-->"),  # HTML comments
    re.compile(r"\\expcitedef\{[^{}]*\}\{(?:[^{}]|\{[^{}]*\})+\}"),
    re.compile(r"\\expciteval\{[^{}]*\}"),
    re.compile(r"\\(?:label|ref|eqref|cite|texttt|usepackage|documentclass)\{[^{}]*\}"),
]
# TeX constructs that can contain literal `%` characters (must be masked BEFORE TEX_COMMENT_RE)
TEX_PRE_COMMENT_PATTERNS = [
    re.compile(r"\\verb\*?([^A-Za-z\s])[^\n]*?\1"),
    re.compile(r"\\url\{[^{}]*\}"),
]
# LaTeX line comments: even number of preceding backslashes (including 0) starts a comment;
# odd number (e.g. `\%` or `\\\%`) is an escaped literal percent sign.
TEX_COMMENT_RE = re.compile(r"(?<!\\)(?:\\\\)*(%[^\n]*)")
TEX_SUFFIXES = {".tex", ".ltx", ".sty"}

# Candidate unanchored metric-like numbers: scientific notation (program or LaTeX) OR decimal float
UNANCHORED_NUM_RE = re.compile(
    r"(?<![A-Za-z0-9_])"
    r"(?:"
    r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)\s*(?:\\times|\\cdot|×)\s*10\^\{?[+-]?\d+\}?"
    r"|"
    r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)[eE][+-]?\d+"
    r"|"
    r"[+-]?\d+\.\d+"
    r")"
    r"(?![A-Za-z0-9_])"
)

# Context patterns immediately preceding a number that indicate a parameter/config/formula rather than a metric
CONFIG_PREFIX_RE = re.compile(
    r"(?:\\?alpha|n|M|domain|eval_points|top_k|lr|temperature|Table|Fig\.?|Figure|Section|Eq\.?|Equation|v)\s*(?:=|:|\s)\s*\$?\s*$",
    re.IGNORECASE,
)
FORMULA_CONTEXT_RE = re.compile(r"1\s*/\s*\(\s*1\s*\+\s*[^)]*$")


@dataclass(frozen=True)
class AnchorMatch:
    kind: str  # "md" or "tex"
    metric_id: str
    reported_text: str
    full_start: int
    full_end: int
    val_start: int
    val_end: int
    line: int


def _offset_to_line(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def normalize_numeric_string(raw_text: str) -> str:
    """Normalize plain or LaTeX scientific notation into a Decimal-parseable string, preserving trailing zeros."""
    s = raw_text.strip()
    if s.startswith("$") and s.endswith("$") and len(s) >= 2:
        s = s[1:-1].strip()
    s = s.replace("\\,", "").replace("~", "").strip()

    m = LATEX_SCI_RE.match(s)
    if m:
        mant = m.group("mant")
        exp = int(m.group("exp"))
        return f"{mant}e{exp}"
    return s


def check_half_ulp(reported_text: str, raw_value: float) -> tuple[bool, float, float]:
    """Compare reported_text against raw_value using Decimal Half-ULP tolerance.

    Returns (passed, abs_diff, tolerance). Never converts reported_text through float first
    so significant trailing zeros (e.g. '0.0370') retain their exact precision.
    Rejects sign flips and silent zero-collapse (non-zero raw_value > 1e-12 reported as 0).
    """
    if not isinstance(raw_value, (int, float)) or isinstance(raw_value, bool) or not math.isfinite(raw_value):
        raise ValueError(f"Non-finite raw_value '{raw_value}'")

    norm_str = normalize_numeric_string(reported_text)
    try:
        d_rep = Decimal(norm_str)
    except InvalidOperation as exc:
        raise ValueError(f"Cannot parse numeric value '{reported_text}' (normalized: '{norm_str}')") from exc

    if not d_rep.is_finite():
        raise ValueError(f"Non-finite reported value '{reported_text}'")

    exp = d_rep.as_tuple().exponent
    if not isinstance(exp, int):
        raise ValueError(f"Unsupported Decimal exponent for '{reported_text}'")

    # Normalize negative zero (-0.0 / -0.000) after extracting the reported exponent
    if d_rep == 0:
        d_rep = Decimal(0)

    d_true = Decimal(str(raw_value))
    if d_true == 0:
        d_true = Decimal(0)

    half_ulp = Decimal("0.5") * (Decimal(10) ** exp)
    guard = min(Decimal("1e-12") * abs(d_true), half_ulp * Decimal("1e-3"))
    tolerance = half_ulp + guard
    abs_diff = abs(d_true - d_rep)

    # Reject sign flips
    if (d_rep > 0 and d_true < 0) or (d_rep < 0 and d_true > 0):
        return False, float(abs_diff), float(tolerance)

    # Reject silent zero-collapse of meaningful non-zero values (e.g. 0.49 -> "0", -0.049 -> "0.0")
    if d_rep == 0 and abs(d_true) > ZERO_COLLAPSE_EPS:
        return False, float(abs_diff), float(tolerance)

    return (abs_diff <= tolerance), float(abs_diff), float(tolerance)


def _extract_header_meta(
    text: str,
) -> tuple[dict | None, int | None, re.Match | None, str | None, str | None]:
    """Return (parsed_dict, line_no, match, kind, error_msg)."""
    m_md = MD_META_RE.search(text)
    if m_md:
        line_no = _offset_to_line(text, m_md.start())
        try:
            parsed = json.loads(m_md.group(1))
            if not isinstance(parsed, dict):
                return None, line_no, m_md, "md", "Header @expcite-meta must be a JSON object."
            return parsed, line_no, m_md, "md", None
        except json.JSONDecodeError as exc:
            return None, line_no, m_md, "md", f"Malformed @expcite-meta JSON: {exc.msg}"

    m_tex = TEX_META_RE.search(text)
    if m_tex:
        line_no = _offset_to_line(text, m_tex.start())
        try:
            parsed = json.loads(m_tex.group(1))
            if not isinstance(parsed, dict):
                return None, line_no, m_tex, "tex", "Header @expcite-meta must be a JSON object."
            return parsed, line_no, m_tex, "tex", None
        except json.JSONDecodeError as exc:
            return None, line_no, m_tex, "tex", f"Malformed @expcite-meta JSON: {exc.msg}"

    return None, None, None, None, None


def _extract_anchors(text: str) -> list[AnchorMatch]:
    anchors: list[AnchorMatch] = []
    for m in MD_ANCHOR_RE.finditer(text):
        anchors.append(
            AnchorMatch(
                kind="md",
                metric_id=m.group("id"),
                reported_text=m.group("val"),
                full_start=m.start(),
                full_end=m.end(),
                val_start=m.start("val"),
                val_end=m.end("val"),
                line=_offset_to_line(text, m.start()),
            )
        )
    for m in TEX_ANCHOR_RE.finditer(text):
        anchors.append(
            AnchorMatch(
                kind="tex",
                metric_id=m.group("id"),
                reported_text=m.group("val"),
                full_start=m.start(),
                full_end=m.end(),
                val_start=m.start("val"),
                val_end=m.end("val"),
                line=_offset_to_line(text, m.start()),
            )
        )
    anchors.sort(key=lambda a: a.full_start)
    return anchors


def _mask_span_preserve_newlines(chars: list[str], start: int, end: int) -> None:
    for i in range(start, end):
        if chars[i] != "\n":
            chars[i] = " "


def _mask_comments_and_code(text: str, is_tex: bool) -> str:
    """Mask comments, code blocks, \\url, and \\verb (preserving newlines) for macro/text checks."""
    chars = list(text)
    for pat in COMMON_MASK_PATTERNS[:3]:  # fenced code, inline code, HTML comments
        for m in pat.finditer(text):
            _mask_span_preserve_newlines(chars, m.start(), m.end())
    if is_tex:
        for pat in TEX_PRE_COMMENT_PATTERNS:
            for m in pat.finditer("".join(chars)):
                _mask_span_preserve_newlines(chars, m.start(), m.end())
        pre_comment_text = "".join(chars)
        for m in TEX_COMMENT_RE.finditer(pre_comment_text):
            _mask_span_preserve_newlines(chars, m.start(1), m.end(1))
    return "".join(chars)


def _build_masked_text(text: str, anchors: list[AnchorMatch], is_tex: bool = False) -> str:
    chars = list(text)
    # 1. Mask all recognized anchored regions first
    for anc in anchors:
        _mask_span_preserve_newlines(chars, anc.full_start, anc.full_end)
    # 2. Mask shared non-metric regions (code blocks, HTML comments, macros, LaTeX commands)
    for pat in COMMON_MASK_PATTERNS:
        for m in pat.finditer(text):
            _mask_span_preserve_newlines(chars, m.start(), m.end())
    # 3. For TeX files: mask \verb and \url BEFORE % comments so literal % inside them does not swallow the line
    if is_tex:
        for pat in TEX_PRE_COMMENT_PATTERNS:
            for m in pat.finditer("".join(chars)):
                _mask_span_preserve_newlines(chars, m.start(), m.end())
        pre_comment_text = "".join(chars)
        for m in TEX_COMMENT_RE.finditer(pre_comment_text):
            _mask_span_preserve_newlines(chars, m.start(1), m.end(1))
    return "".join(chars)


def _collect_param_number_strings(obj: Any, out: set[str]) -> None:
    """Recursively collect numeric parameter string representations to avoid false unanchored warnings."""
    if isinstance(obj, bool) or obj is None:
        return
    if isinstance(obj, int):
        out.add(str(obj))
    elif isinstance(obj, float) and math.isfinite(obj):
        out.add(str(obj))
        out.add(f"{obj:g}")
    elif isinstance(obj, (list, tuple)):
        for item in obj:
            _collect_param_number_strings(item, out)
    elif isinstance(obj, dict):
        for v in obj.values():
            _collect_param_number_strings(v, out)


def _is_excluded_unanchored(masked_text: str, match: re.Match, config_values: set[str]) -> bool:
    token = match.group(0).strip()
    if token in config_values:
        return True

    line_start = masked_text.rfind("\n", 0, match.start()) + 1
    prefix = masked_text[line_start : match.start()]
    if CONFIG_PREFIX_RE.search(prefix):
        return True
    if FORMULA_CONTEXT_RE.search(prefix):
        return True
    if "[" in prefix[-10:] and "]" in masked_text[match.end() : match.end() + 10]:
        return True
    return False


def _load_historical_records(
    history_root: Path,
    exclude_run_id: str,
    max_scan: int = MAX_HISTORY_SCAN,
) -> list[ProvenanceRecord]:
    """Load up to max_scan newest sibling runs/*/provenance.json safely within history_root."""
    if not history_root.exists() or not history_root.is_dir():
        return []

    resolved_root = history_root.resolve()
    candidates: list[Path] = []
    for prov_file in history_root.glob("*/provenance.json"):
        try:
            resolved_file = prov_file.resolve()
        except OSError:
            continue
        # Prevent symlink escape outside history_root
        if not resolved_file.is_relative_to(resolved_root):
            continue
        candidates.append(resolved_file)

    # Sort newest-first by run folder name (ISO UTC prefix) before reading, capped at max_scan
    candidates.sort(key=lambda p: p.parent.name, reverse=True)
    candidates = candidates[:max_scan]

    records: list[ProvenanceRecord] = []
    for prov_file in candidates:
        try:
            data = json.loads(prov_file.read_text(encoding="utf-8"))
            rec = ProvenanceRecord.model_validate(data)
        except Exception:
            continue
        if rec.run_id == exclude_run_id:
            continue
        records.append(rec)
    records.sort(key=lambda r: (r.created_at_utc, r.run_id), reverse=True)
    return records


def _format_params_brief(params: dict[str, Any]) -> str:
    if not params:
        return "params={}"
    parts = [f"{k}={v}" for k, v in params.items()]
    return ", ".join(parts)


def _find_historical_match(
    reported_text: str,
    metric_id: str,
    historical_records: list[ProvenanceRecord],
) -> HistoricalMatch | None:
    """Return the newest historical run whose metric matches reported_text, with total collision count."""
    matches: list[tuple[ProvenanceRecord, MetricRecord]] = []
    for hist in historical_records:
        hist_metric = hist.metrics.get(metric_id)
        if hist_metric is None:
            continue
        try:
            ok, _, _ = check_half_ulp(reported_text, hist_metric.raw_value)
        except ValueError:
            continue
        if ok:
            matches.append((hist, hist_metric))

    if not matches:
        return None

    newest, newest_metric = matches[0]
    return HistoricalMatch(
        run_id=newest.run_id,
        params_hash=newest.params_hash,
        params=dict(newest.params),
        created_at_utc=newest.created_at_utc,
        display_value=newest_metric.display_value,
        matched_raw_value=newest_metric.raw_value,
        candidate_count=len(matches),
    )


def audit_document(
    document_path: Path,
    record: ProvenanceRecord,
    strict: bool = False,
    history_root: Path | None = None,
) -> tuple[VerifyReport, str]:
    """Audit a Markdown or LaTeX manuscript against a ProvenanceRecord."""
    text = document_path.read_text(encoding="utf-8")
    is_tex = document_path.suffix.lower() in TEX_SUFFIXES
    findings: list[VerifyFinding] = []
    historical_records: list[ProvenanceRecord] | None = None

    meta, meta_line, meta_match, _, meta_err = _extract_header_meta(text)
    if meta_err is not None:
        findings.append(
            VerifyFinding(
                code="INVALID_META",
                severity="ERROR",
                line=meta_line or 1,
                reported_text=meta_match.group(1) if meta_match else None,
                message=f"{meta_err} Fix or remove the corrupted @expcite-meta header.",
            )
        )

    doc_params_hash = meta.get("params_hash") if isinstance(meta, dict) else None

    if doc_params_hash is not None and doc_params_hash != record.params_hash:
        findings.append(
            VerifyFinding(
                code="STALE_RUN",
                severity="ERROR",
                line=meta_line or 1,
                reported_text=str(doc_params_hash),
                expected_display=record.params_hash,
                message=(
                    f"Document header params_hash '{doc_params_hash}' does not match "
                    f"provenance params_hash '{record.params_hash}' (run_id={record.run_id})."
                ),
            )
        )

    anchors = _extract_anchors(text)
    for anc in anchors:
        metric = record.metrics.get(anc.metric_id)
        if metric is None:
            findings.append(
                VerifyFinding(
                    code="UNKNOWN_METRIC_ID",
                    severity="ERROR",
                    line=anc.line,
                    metric_id=anc.metric_id,
                    reported_text=anc.reported_text,
                    message=f"Metric ID '{anc.metric_id}' does not exist in provenance run '{record.run_id}'.",
                )
            )
            continue

        try:
            ok, abs_diff, tol = check_half_ulp(anc.reported_text, metric.raw_value)
        except ValueError as exc:
            findings.append(
                VerifyFinding(
                    code="VALUE_MISMATCH",
                    severity="ERROR",
                    line=anc.line,
                    metric_id=anc.metric_id,
                    reported_text=anc.reported_text,
                    expected_display=metric.display_value,
                    raw_value=metric.raw_value,
                    message=f"Unparseable numeric claim: {exc}",
                )
            )
            continue

        if ok:
            findings.append(
                VerifyFinding(
                    code="PASS",
                    severity="PASS",
                    line=anc.line,
                    metric_id=anc.metric_id,
                    reported_text=anc.reported_text,
                    expected_display=metric.display_value,
                    raw_value=metric.raw_value,
                    abs_diff=abs_diff,
                    tolerance=tol,
                    message=f"Verified within Half-ULP tolerance (|diff|={abs_diff:.3e} <= {tol:.3e}).",
                )
            )
        else:
            hist_match: HistoricalMatch | None = None
            if history_root is not None:
                if historical_records is None:
                    historical_records = _load_historical_records(history_root, exclude_run_id=record.run_id)
                hist_match = _find_historical_match(anc.reported_text, anc.metric_id, historical_records)

            msg = (
                f"Value mismatch for '{anc.metric_id}': reported '{anc.reported_text}' vs "
                f"true {metric.raw_value:.6e} (|diff|={abs_diff:.3e} > Half-ULP tol {tol:.3e})."
            )
            if hist_match is not None:
                extra = (
                    f" (+{hist_match.candidate_count - 1} other matching historical run(s))"
                    if hist_match.candidate_count > 1
                    else ""
                )
                msg += (
                    f" Matches historical run '{hist_match.run_id}' "
                    f"({_format_params_brief(hist_match.params)}, hash={hist_match.params_hash}){extra}."
                )

            findings.append(
                VerifyFinding(
                    code="VALUE_MISMATCH",
                    severity="ERROR",
                    line=anc.line,
                    metric_id=anc.metric_id,
                    reported_text=anc.reported_text,
                    expected_display=metric.display_value,
                    raw_value=metric.raw_value,
                    abs_diff=abs_diff,
                    tolerance=tol,
                    matched_historical_run=hist_match,
                    message=msg,
                )
            )

    # Verify \expciteval{id} macro references outside comments/code so dangling IDs cannot slip through
    macro_scan_text = _mask_comments_and_code(text, is_tex=is_tex)
    for m_val in TEX_MACRO_VAL_RE.finditer(macro_scan_text):
        mid = m_val.group("id")
        if mid not in record.metrics:
            findings.append(
                VerifyFinding(
                    code="UNKNOWN_METRIC_ID",
                    severity="ERROR",
                    line=_offset_to_line(text, m_val.start()),
                    metric_id=mid,
                    reported_text=m_val.group(0),
                    message=f"Macro reference '\\expciteval{{{mid}}}' does not exist in provenance run '{record.run_id}'.",
                )
            )

    # Scan masked text for unanchored metric-like numbers
    masked = _build_masked_text(text, anchors, is_tex=is_tex)
    config_vals: set[str] = set()
    _collect_param_number_strings(record.params, config_vals)

    for m in UNANCHORED_NUM_RE.finditer(masked):
        if _is_excluded_unanchored(masked, m, config_vals):
            continue
        token = m.group(0).strip()
        findings.append(
            VerifyFinding(
                code="UNANCHORED_NUMBER",
                severity="WARNING",
                line=_offset_to_line(text, m.start()),
                reported_text=token,
                message=(
                    f"Unanchored numerical claim '{token}' has no expcite provenance anchor. "
                    "Bind it to a metric_id or ignore if non-metric."
                ),
            )
        )

    findings.sort(key=lambda f: (f.line, 0 if f.severity == "ERROR" else 1 if f.severity == "WARNING" else 2))

    error_count = sum(1 for f in findings if f.severity == "ERROR")
    warning_count = sum(1 for f in findings if f.severity == "WARNING")
    passed = (error_count == 0) and (not strict or warning_count == 0)
    exit_code = 0 if passed else 1

    try:
        doc_display = document_path.resolve().relative_to(Path.cwd().resolve()).as_posix()
    except ValueError:
        doc_display = document_path.name

    report = VerifyReport(
        document_path=doc_display,
        provenance_run_id=record.run_id,
        provenance_params_hash=record.params_hash,
        document_params_hash=doc_params_hash,
        strict=strict,
        passed=passed,
        exit_code=exit_code,
        checked_anchors=len(anchors),
        error_count=error_count,
        warning_count=warning_count,
        findings=findings,
    )
    return report, text


def _format_replacement_preserving_style(original_val: str, metric: MetricRecord) -> str:
    """Format metric value preserving original $...$ wrapper and LaTeX \\times style."""
    s = original_val.strip()
    wrapped_dollar = s.startswith("$") and s.endswith("$") and len(s) >= 2
    inner = s[1:-1].strip() if wrapped_dollar else s
    uses_latex_sci = ("\\times" in inner) or ("\\cdot" in inner) or ("×" in inner)

    formatted = metric.latex_value if uses_latex_sci else metric.display_value
    if wrapped_dollar:
        return f"${formatted}$"
    return formatted


def sync_document(
    document_path: Path,
    record: ProvenanceRecord,
) -> tuple[str, int, list[str]]:
    """Refresh mismatched anchored values and header metadata while preserving PASS values and never guessing unknown IDs.

    Returns (synced_text, updated_anchor_count, skipped_unknown_ids).
    """
    text = document_path.read_text(encoding="utf-8")
    anchors = _extract_anchors(text)

    replacements: list[tuple[int, int, str]] = []
    skipped_unknown: list[str] = []
    updated_count = 0

    for anc in anchors:
        metric = record.metrics.get(anc.metric_id)
        if metric is None:
            skipped_unknown.append(anc.metric_id)
            continue

        try:
            ok, _, _ = check_half_ulp(anc.reported_text, metric.raw_value)
        except ValueError:
            ok = False

        if not ok:
            new_val = _format_replacement_preserving_style(anc.reported_text, metric)
            replacements.append((anc.val_start, anc.val_end, new_val))
            updated_count += 1

    meta, _, meta_match, meta_kind, meta_err = _extract_header_meta(text)
    if meta_match is not None and meta_err is None:
        new_meta = dict(meta) if isinstance(meta, dict) else {}
        new_meta["run_id"] = record.run_id
        new_meta["params_hash"] = record.params_hash
        meta_json = json.dumps(new_meta, ensure_ascii=False, allow_nan=False)
        if meta_kind == "md":
            new_header = f"<!-- @expcite-meta: {meta_json} -->"
        else:
            new_header = f"% @expcite-meta: {meta_json}"
        replacements.append((meta_match.start(), meta_match.end(), new_header))

    replacements.sort(key=lambda r: r[0], reverse=True)
    synced = text
    for start, end, new_str in replacements:
        synced = synced[:start] + new_str + synced[end:]

    return synced, updated_count, skipped_unknown
