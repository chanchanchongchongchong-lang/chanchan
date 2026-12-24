# expcite — Universal Citation-Grade Numerical Provenance & Anti-Hallucination Framework

> **Make every number in a scientific paper or AI evaluation report traceable back to its exact experiment run, parameters, and source — like a literature citation.**

`expcite` (`v0.2.0` / V1.2) is a lightweight, offline-first Python framework, CLI, and Agent/MCP tool designed to eliminate the most common silent failure mode in research and AI engineering: **updating experiment parameters or model checkpoints in code while leaving stale, mis-transcribed, or hallucinated numbers inside Markdown/LaTeX tables and analysis prose**.

---

## 1. Why expcite? (Universal Core + Deterministic Audit)

Whether you are evaluating a **RAG / LLM pipeline** (`Accuracy`, `F1`, `MRR@5`, `P95 Latency`) or running a **numerical analysis benchmark** (`L_inf` / `L_2` errors), `expcite` closes the loop between execution and writing in 3 steps:

1. **Universal Recording (Zero Lock-In)**:
   - **3-line Python SDK**: `expcite.record(metrics, params=..., experiment_name=...)`
   - **CLI Ingestion**: `expcite ingest metrics.json` or `expcite ingest metrics.csv --param top_k=5`
   - Emits `provenance.json`, `metrics_macros.tex` (`\expcitedef` / `\expciteval`), `table_metrics.tex`, and a self-contained offline interactive `report.html`.
2. **Deterministic Audit (`verify`) + Historical Reverse-Lookup + Safe Self-Healing (`--sync`)**:
   - Audits any Markdown (`<!--@expcite:id-->`) or LaTeX (`\expcite{id}{$...$}` / `\expciteval{id}`) draft with **Decimal Half-ULP rounding tolerance** (accepts valid rounding like `0.91` for `0.9134`, catches `+1 ULP` typos, silent zero-collapse, sign flips, and malformed `@expcite-meta`).
   - **Automatic Historical Attribution**: When `VALUE_MISMATCH` occurs, `expcite` scans sibling `runs/*/provenance.json` (capped & symlink-safe) and pinpoints **which earlier run_id and parameter snapshot** (e.g., `top_k=3, reranker=none` or `alpha=10`) the stale number originated from, including multi-run collision counts.
   - **Safety boundary**: `--sync --output <new_file>` refreshes mismatched values while preserving valid rounded values, blocking in-place overwrites (`samefile`), and **refusing to guess unknown `metric_id`s**.
3. **Zero-Backend Offline HTML Workbench**:
   - Every `ingest`, `record()`, `demo runge`, and `verify --html-out` emits standalone HTML pages protected by strict Jinja2 `autoescape=True`, `| tojson`, zero `innerHTML`, and an offline `Content-Security-Policy` meta tag.

---

## 2. 2-Minute Quickstart

**Requirements**: Python `3.10+` only (no Docker, no database, no Node.js, no TeXLive, no API keys). Heavy plotting dependencies (`matplotlib`, `SciencePlots`) are decoupled into the optional `[plot]` extra.

### Install
```bash
git clone https://github.com/chanchanchongchongchong-lang/chanchan.git expcite
cd expcite
python -m venv .venv

# Windows PowerShell:
.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

# Lightweight core (ingest, record, verify, inspect, diff, HTML/LaTeX):
pip install -e .

# Optional extras:
# pip install -e ".[plot]"   # Matplotlib + SciencePlots figures for Runge demo
# pip install -e ".[mcp]"    # Optional FastMCP stdio server
# pip install -e ".[full]"   # Both plot + mcp
```

### Workflow A: Universal AI / RAG Evaluation Audit (3-Line SDK or CLI `ingest`)

**Option 1 — 3-line Python SDK (`expcite.record`)**:
```python
import expcite

rec, prov_path = expcite.record(
    {"rag.accuracy": 0.9134, "rag.f1": 0.8926, "rag.mrr_at_5": 0.8462},
    params={"model": "qwen2.5-7b-instruct", "top_k": 5, "reranker": "bge-reranker-v2"},
    experiment_name="rag_eval_benchmark",
)
```

**Option 2 — CLI `ingest` (Flat JSON or CSV) + Historical Attribution**:
```bash
# 1. Ingest baseline (v1: top_k=3, reranker=none) and upgraded (v2: top_k=5, bge-reranker-v2)
expcite ingest examples/ai_eval/rag_v1_metrics.json --out-dir runs_rag
expcite ingest examples/ai_eval/rag_v2_metrics.json --out-dir runs_rag

# (Or ingest flat CSV with repeatable --param flags)
expcite ingest examples/ai_eval/rag_v2_metrics.csv --name rag_csv --param top_k=5 --param reranker=bge-v2 --out-dir runs_rag

# 2. Audit the RAG draft — automatically traces stale F1=0.842 back to the v1 top_k=3 run!
expcite verify examples/ai_eval/rag_eval_draft.md \
  --against runs_rag/latest/provenance.json \
  --html-out runs_rag/rag_audit.html

# 3. Auto-sync mismatched numbers into a new file (preserves valid 0.91 rounding)
expcite verify examples/ai_eval/rag_eval_draft.md \
  --against runs_rag/latest/provenance.json \
  --sync --output runs_rag/rag_eval_synced.md
```

### Workflow B: Built-in Numerical Analysis Benchmark (`expcite demo runge`)
*(Backward-compatible alias `expcite run` is preserved for existing scripts and CI.)*
```bash
expcite demo runge --alpha 25.0 --nodes 8,12,16,20 --out-dir runs
expcite inspect runge.n16.lagrange_chebyshev.linf --run runs/latest --json
expcite verify examples/tampered_draft.md --against runs/latest/provenance.json --html-out runs/audit.html
expcite demo runge --alpha 10.0 --nodes 8,12,16,20 --out-dir runs
expcite diff runs/<run_alpha25>/provenance.json runs/latest/provenance.json
```

### Interactive Live Demo Previews (Pre-Generated & GitHub Pages Ready)
- [`examples/index.html`](examples/index.html) — 4-tab workbench switching between **RAG Eval Report**, **RAG Audit Diff (History Trace)**, **Runge Benchmark Report**, and **Runge Audit Diff**.
- [`examples/sample_ai_eval_report.html`](examples/sample_ai_eval_report.html) & [`examples/sample_ai_eval_audit.html`](examples/sample_ai_eval_audit.html) — Universal AI/RAG evaluation provenance & stale-metric attribution.
- [`examples/sample_report.html`](examples/sample_report.html) & [`examples/sample_audit.html`](examples/sample_audit.html) — Built-in Generalized Runge benchmark & audit diff.

> **Cross-Platform CI**: Cold-install verification on both `ubuntu-latest` and `windows-latest` (Python `3.10` & `3.12`) without plotting extras is automated in [`.github/workflows/ci.yml`](.github/workflows/ci.yml).

---

## 3. Verification Contract & Exit Codes

### CLI Exit Codes
| Code | Meaning |
|---:|---|
| `0` | Execution succeeded / audit passed (no `ERROR`; under `--strict`, also no `WARNING`) |
| `1` | Audit detected `ERROR` (`VALUE_MISMATCH`, `STALE_RUN`, `UNKNOWN_METRIC_ID`, `INVALID_META`) or `WARNING` under `--strict` |
| `2` | Invalid CLI arguments, missing file, `samefile` overwrite attempt, or invalid configuration |

### Built-in Runge Benchmark Check
- Function: $f(x) = \frac{1}{1 + \alpha x^2}$ on $[-1, 1]$, `np.linspace(-1.0, 1.0, 2001)`, 4 methods (`lagrange_equidistant`, `lagrange_chebyshev`, `cubic_spline`, `pchip`).
- Signature check ($n = 16$ Chebyshev-Lobatto $L_\infty$ error): $\alpha = 25.0 \to$ `3.671e-02` (`hash=932d0b0337af`), $\alpha = 10.0 \to$ `6.256e-03` (`hash=4c8c6f0184b7`).

---

## 4. Agent Harness & Sandboxed MCP Server

`expcite` follows the decoupled **`Deterministic Core + JSON CLI + SKILL.md + Sandboxed MCP`** architecture (compatible with Codex, Claude Code, Gemini CLI, and DeepSeek Harness):

- **Agent Skill**: [`skills/expcite-provenance/SKILL.md`](skills/expcite-provenance/SKILL.md)
- **Sandboxed stdio MCP Server**: [`src/expcite/mcp_server.py`](src/expcite/mcp_server.py)
  - Exposes `expcite_ingest`, `expcite_run`, `expcite_inspect`, `expcite_verify`, `expcite_sync`.
  - Enforces `--workspace-root` (`Path.is_relative_to`), `--read-only` (disables all disk writes including `html_out`), `samefile` protection, and resource caps (`eval_points <= 50,000`, `len(n_list) <= 12`, `max(n) <= 64`).
- **DeepSeek Harness Overlay Example**: [`adapters/dsh/cordis.patch.example.yml`](adapters/dsh/cordis.patch.example.yml)

---

## 5. Development & Testing

```bash
pip install -e ".[dev]"
pytest -q
```

Repository layout:
```text
expcite/
├── pyproject.toml              # Core deps + optional [plot], [mcp], [dev], [full]
├── src/expcite/
│   ├── __init__.py             # Public 3-line SDK: expcite.record()
│   ├── schemas.py              # Universal Pydantic v2 contracts (FiniteFloat, generic params)
│   ├── core/ingest.py          # Flat JSON/CSV ingestor + expcite.record()
│   ├── core/provenance.py      # Canonical -0.0-safe hashing, git fingerprint, LATEST pointer
│   ├── core/runge.py           # Built-in Generalized Runge benchmark solver
│   ├── render/plots.py         # Optional [plot] Matplotlib + SciencePlots generator
│   ├── render/artifacts.py     # Strict autoescape HTML + custom-delimiter LaTeX renderer
│   ├── verify/auditor.py       # Half-ULP, zero-collapse guard, MD/TeX masking, history lookup
│   ├── cli.py                  # Typer CLI (ingest, demo runge, run alias, inspect, verify, diff)
│   ├── mcp_server.py           # Sandboxed FastMCP stdio server
│   └── templates/              # CSP-hardened, zero-innerHTML Jinja2 templates
├── examples/
│   ├── ai_eval/                # Universal AI/RAG evaluation JSON, CSV & draft fixtures
│   └── ...                     # Pre-rendered offline HTML workbenches & index.html
└── tests/                      # 45 unit, security, and end-to-end pytest cases
```

---

## 6. Thesis Dogfooding & V1.0 -> V1.2 Engineering Evolution

`expcite` originated from dogfooding the author's own undergraduate thesis workflow (generalized Runge interpolation experiments) and evolved through strict adversarial code audits into a universal verification framework:

| Milestone | Key Audit Findings / Real Pain Points | Engineering Resolution |
|---|---|---|
| **V1.0** | Manual transcription errors and stale tables across parameter sweeps | Deterministic `provenance.json`, Half-ULP verifier, safe `--sync`, offline HTML workbench |
| **V1.1** | `NaN`/`Inf` & `1e-9` guard inflation; MD `50%` comment swallowing; `.html.j2` autoescape bypass; unconstrained MCP paths; hard-to-debug stale values | `FiniteFloat` + `allow_nan=False`, `min(1e-12*\|d_true\|, half_ulp*1e-3)` guard, split MD/TeX masking, strict `autoescape=True` + `\| tojson`, MCP sandbox (`--workspace-root`, `--read-only`, `samefile`, caps), and automatic historical reverse-lookup |
| **V1.2 (`v0.2.0`)** | Solver lock-in to Runge; generic `HistoricalMatch` coupling; zero-collapse (`0.49 -> 0`) & `-0.0` hash drift; TeX `\url`/`\verb` `%` handling; malformed meta & `\expciteval` dangling IDs; DOM `innerHTML` & heavy plotting deps | Universal `ProvenanceRecord` + `expcite ingest` (JSON/CSV) + 3-line `expcite.record()` + AI/RAG eval showcase; Runge moved to `demo runge` (keeping `run` alias); generic `HistoricalMatch` with scan cap (`50`), symlink check, and collision `candidate_count`; zero-collapse/sign-flip guard; `\url`/`\verb` pre-masking, `INVALID_META`, `\expciteval` check; zero `innerHTML` + Meta CSP; `[plot]` optional split & `windows-latest` CI |

---

## 7. V2 LLM Roadmap (Offline-First Core -> Optional Model Loop)

The deterministic kernel runs 100% offline. In V2, an optional LLM layer can sit **above** `expcite` to draft analysis paragraphs with `\expcite{id}{val}` / `<!--@expcite:id-->` anchors directly from `provenance.json`, gated by `expcite verify --strict` before presentation.
