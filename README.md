# expcite

Keep numbers in Markdown and LaTeX drafts in sync with experiment runs.

`expcite` (`v0.2.0`) is a lightweight, offline-first Python library, CLI, and optional MCP server that binds reported numbers in papers or evaluation reports to their underlying `provenance.json` runs. It catches stale values, rounding typos, and unanchored figures before you submit or publish.

## Overview

Whether you are tracking a RAG/LLM evaluation (`Accuracy`, `F1`, `MRR@5`, `P95 Latency`) or a numerical analysis benchmark (`L_inf` / `L_2` errors), `expcite` works in three steps:

1. Record metrics from Python or the CLI.
   Use `expcite.record(metrics, params=..., experiment_name=...)` in Python, or `expcite ingest metrics.json` / `expcite ingest metrics.csv --param top_k=5` from the terminal. Each run writes `provenance.json`, `metrics_macros.tex` (`\expcitedef` / `\expciteval`), `table_metrics.tex`, and a self-contained offline `report.html`.
2. Audit drafts and trace stale numbers back to earlier runs.
   `expcite verify` checks Markdown (`<!--@expcite:id-->`) and LaTeX (`\expcite{id}{$...$}` / `\expciteval{id}`) files using Decimal Half-ULP rounding rules. Valid rounding (such as `0.91` for `0.9134`) passes; `+1 ULP` typos, zero-collapse, sign flips, and malformed `@expcite-meta` headers fail. When a `VALUE_MISMATCH` occurs, `expcite` scans sibling `runs/*/provenance.json` files (capped and symlink-safe) to identify which earlier `run_id` and parameter snapshot produced the stale value. Running `--sync --output <new_file>` updates mismatched values into a new file while keeping valid rounded values intact, blocking in-place overwrites (`samefile`), and refusing to guess unknown `metric_id` entries.
3. Inspect results in a standalone offline HTML page.
   Every `ingest`, `record()`, `demo runge`, and `verify --html-out` generates a single-file HTML report (Jinja2 `autoescape=True`, `| tojson`, no `innerHTML`, offline `Content-Security-Policy` meta tag).

## Quickstart

Requires Python `3.10+`. No Docker, database, Node.js, TeXLive, or API keys are needed. Plotting dependencies (`matplotlib`, `SciencePlots`) are optional under `[plot]`.

### Installation

```bash
git clone https://github.com/chanchanchongchongchong-lang/chanchan.git expcite
cd expcite
python -m venv .venv

# Windows PowerShell:
.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

# Core package (ingest, record, verify, inspect, diff, HTML/LaTeX):
pip install -e .

# Optional extras:
# pip install -e ".[plot]"   # Matplotlib + SciencePlots figures for the Runge demo
# pip install -e ".[mcp]"    # FastMCP stdio server
# pip install -e ".[full]"   # Both plot and mcp
```

### Workflow A: AI / RAG Evaluation Audit

Python SDK (`expcite.record`):

```python
import expcite

rec, prov_path = expcite.record(
    {"rag.accuracy": 0.9134, "rag.f1": 0.8926, "rag.mrr_at_5": 0.8462},
    params={"model": "qwen2.5-7b-instruct", "top_k": 5, "reranker": "bge-reranker-v2"},
    experiment_name="rag_eval_benchmark",
)
```

CLI `ingest` (flat JSON or CSV) and historical attribution:

```bash
# 1. Ingest baseline (v1: top_k=3, reranker=none) and upgraded (v2: top_k=5, bge-reranker-v2)
expcite ingest examples/ai_eval/rag_v1_metrics.json --out-dir runs_rag
expcite ingest examples/ai_eval/rag_v2_metrics.json --out-dir runs_rag

# Or ingest flat CSV with repeatable --param flags:
expcite ingest examples/ai_eval/rag_v2_metrics.csv --name rag_csv --param top_k=5 --param reranker=bge-v2 --out-dir runs_rag

# 2. Audit the RAG draft (traces stale F1=0.842 back to the v1 top_k=3 run)
expcite verify examples/ai_eval/rag_eval_draft.md \
  --against runs_rag/latest/provenance.json \
  --html-out runs_rag/rag_audit.html

# 3. Sync mismatched numbers into a new file (keeps valid 0.91 rounding)
expcite verify examples/ai_eval/rag_eval_draft.md \
  --against runs_rag/latest/provenance.json \
  --sync --output runs_rag/rag_eval_synced.md
```

### Workflow B: Built-in Runge Interpolation Demo

The backward-compatible alias `expcite run` is preserved for existing scripts and CI.

```bash
expcite demo runge --alpha 25.0 --nodes 8,12,16,20 --out-dir runs
expcite inspect runge.n16.lagrange_chebyshev.linf --run runs/latest --json
expcite verify examples/tampered_draft.md --against runs/latest/provenance.json --html-out runs/audit.html
expcite demo runge --alpha 10.0 --nodes 8,12,16,20 --out-dir runs
expcite diff runs/<run_alpha25>/provenance.json runs/latest/provenance.json
```

### Live HTML Previews

Pre-generated HTML pages hosted via GitHub Pages:

- [`examples/index.html`](examples/index.html) (4-tab entry switching between RAG Eval Report, RAG Audit Diff, Runge Report, and Runge Audit Diff)
- [`examples/sample_ai_eval_report.html`](examples/sample_ai_eval_report.html) and [`examples/sample_ai_eval_audit.html`](examples/sample_ai_eval_audit.html)
- [`examples/sample_report.html`](examples/sample_report.html) and [`examples/sample_audit.html`](examples/sample_audit.html)

Cold-install CI runs on `ubuntu-latest` and `windows-latest` (Python `3.10` and `3.12`) in [`.github/workflows/ci.yml`](.github/workflows/ci.yml).

## Verification Contract and Exit Codes

| Code | Meaning |
|---:|---|
| `0` | Execution succeeded / audit passed (no `ERROR`; under `--strict`, also no `WARNING`) |
| `1` | Audit detected `ERROR` (`VALUE_MISMATCH`, `STALE_RUN`, `UNKNOWN_METRIC_ID`, `INVALID_META`) or `WARNING` under `--strict` |
| `2` | Invalid CLI arguments, missing file, `samefile` overwrite attempt, or invalid configuration |

Built-in Runge check details:
- Function: $f(x) = \frac{1}{1 + \alpha x^2}$ on $[-1, 1]$, `np.linspace(-1.0, 1.0, 2001)`, 4 methods (`lagrange_equidistant`, `lagrange_chebyshev`, `cubic_spline`, `pchip`).
- Reference $n = 16$ Chebyshev-Lobatto $L_\infty$ error: $\alpha = 25.0$ gives `3.671e-02` (`hash=932d0b0337af`); $\alpha = 10.0$ gives `6.256e-03` (`hash=4c8c6f0184b7`).

## Agent Skill and Sandboxed MCP Server

`expcite` separates the offline core from agent integrations (compatible with Codex, Claude Code, Gemini CLI, and DeepSeek Harness):

- Skill definition: [`skills/expcite-provenance/SKILL.md`](skills/expcite-provenance/SKILL.md)
- Sandboxed stdio MCP server: [`src/expcite/mcp_server.py`](src/expcite/mcp_server.py), exposing `expcite_ingest`, `expcite_run`, `expcite_inspect`, `expcite_verify`, and `expcite_sync`. Supports `--workspace-root` (`Path.is_relative_to`), `--read-only` (blocks all disk writes including `html_out`), `samefile` protection, and resource limits (`eval_points <= 50,000`, `len(n_list) <= 12`, `max(n) <= 64`).
- DeepSeek Harness overlay example: [`adapters/dsh/cordis.patch.example.yml`](adapters/dsh/cordis.patch.example.yml)

## Development and Testing

```bash
pip install -e ".[dev]"
pytest -q
```

Repository layout:

```text
expcite/
├── pyproject.toml              # Core deps + optional [plot], [mcp], [dev], [full]
├── src/expcite/
│   ├── __init__.py             # Public SDK: expcite.record()
│   ├── schemas.py              # Pydantic v2 schemas (FiniteFloat, generic params)
│   ├── core/ingest.py          # Flat JSON/CSV ingestor + expcite.record()
│   ├── core/provenance.py      # Canonical -0.0-safe hashing, git fingerprint, LATEST pointer
│   ├── core/runge.py           # Built-in Generalized Runge benchmark solver
│   ├── render/plots.py         # Optional [plot] Matplotlib + SciencePlots generator
│   ├── render/artifacts.py     # Autoescape HTML + custom-delimiter LaTeX renderer
│   ├── verify/auditor.py       # Half-ULP, zero-collapse guard, MD/TeX masking, history lookup
│   ├── cli.py                  # Typer CLI (ingest, demo runge, run alias, inspect, verify, diff)
│   ├── mcp_server.py           # Sandboxed FastMCP stdio server
│   └── templates/              # CSP-hardened, zero-innerHTML Jinja2 templates
├── examples/
│   ├── ai_eval/                # AI/RAG evaluation JSON, CSV, and draft fixtures
│   └── ...                     # Pre-rendered offline HTML pages and index.html
└── tests/                      # 45 unit, security, and end-to-end pytest cases
```

## Changelog

`expcite` started as a small helper for my undergraduate thesis (generalized Runge interpolation experiments) and grew into a general metric verification CLI:

| Version | Issues Addressed | Changes |
|---|---|---|
| `v0.1.0` (V1.0) | Manual copy mistakes and stale tables after changing experiment parameters | Added `provenance.json`, Half-ULP verifier, `--sync`, and offline HTML report |
| `v0.1.1` (V1.1) | `NaN`/`Inf` handling, Markdown `%` comment masking, `.html.j2` autoescape bypass, unconstrained MCP paths, tracing stale values | Added `FiniteFloat` + `allow_nan=False`, split MD/TeX masking, `autoescape=True` + `\| tojson`, MCP `--workspace-root` / `--read-only` / caps, and historical reverse-lookup |
| `v0.2.0` (V1.2) | Tight coupling to Runge solver, zero-collapse (`0.49 -> 0`) and `-0.0` hash drift, TeX `\url`/`\verb` `%` edge cases, `innerHTML` usage, heavy plot dependencies | Added generic `ProvenanceRecord`, `expcite ingest` (JSON/CSV), `expcite.record()`, AI/RAG eval fixtures, `demo runge` (keeping `run` alias), capped symlink-safe history scan with `candidate_count`, zero-collapse/sign-flip checks, `\url`/`\verb` pre-masking, zero `innerHTML` + Meta CSP, `[plot]` extra split, and `windows-latest` CI |

## Planned Work (V2)

The core verifier stays offline. Next step is an optional LLM drafting layer on top of `expcite` that generates analysis paragraphs with `\expcite{id}{val}` or `<!--@expcite:id-->` anchors from `provenance.json` and gates output through `expcite verify --strict`.
