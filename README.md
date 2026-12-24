# expcite — Citation-Grade Numerical Provenance for Scientific Writing

> **Make every number in a scientific manuscript traceable back to its exact experiment run, parameters, and solver source line — like a literature citation.**

`expcite` is a lightweight, offline-first Python CLI and Agent-ready tool designed to eliminate the most common silent failure mode in computational research writing: **updating experiment parameters in code while leaving stale, mis-transcribed, or hallucinated numbers inside LaTeX tables and analysis paragraphs**.

---

## 1. Product Motivation & Core Workflow

In day-to-day numerical analysis and scientific computing workflows, researchers repeatedly cycle through:
`tune parameters -> re-run script -> regenerate figures -> hand-copy errors into LaTeX tables -> revise narrative prose`.

Manual transcription and LLM-assisted drafting both break silently when parameters change. `expcite` closes this gap with a **two-layer anti-hallucination loop** demonstrated on a single canonical benchmark (Generalized Runge multi-strategy interpolation, $f(x) = 1 / (1 + \alpha x^2)$):

1. **Pre-binding (Zero Hand-Copying)**: Every run emits `provenance.json` alongside auto-generated `table_errors.tex` (`booktabs` three-line table) and `metrics_macros.tex` (`\expcitedef` / `\expciteval`, safely namespaced to avoid collisions with `\usepackage{physics}` / `physics3`).
2. **Post-hoc Deterministic Audit (`verify`) + Safe Self-Healing (`--sync`)**:
   - Verifies any Markdown (`<!--@expcite:id-->`) or LaTeX (`\expcite{id}{$...$}`) draft against `provenance.json` using **Decimal Half-ULP rounding tolerance** (accepts legitimate rounding like `0.037`, catches `+1 ULP` typos like `3.672e-02` and stale values from older runs).
   - Flags unanchored numerical claims as `WARNING` (promoted to exit code `1` under `--strict`), while keeping `VALUE_MISMATCH`, `STALE_RUN`, and `UNKNOWN_METRIC_ID` as `ERROR` (exit code `1`).
   - **Safety boundary**: `--sync` refreshes mismatched values and header hashes while preserving valid rounded numbers, and **refuses to guess or silently alter unknown `metric_id`s**.
3. **Interactive Zero-Backend HTML Workbench**: Every `run` and `verify --html-out` renders self-contained single-file HTML pages (`report.html` and `audit_report.html`) — double-click offline to click any number and inspect its full-precision float, parameter hash, formula, and solver source line.

---

## 2. 2-Minute Zero-Dependency Quickstart

**Requirements**: Python `3.10+` only (no Docker, no local database, no Node.js, no TeXLive required, no API keys).

### Install
```bash
git clone <your-repo-url>
cd expcite
python -m venv .venv

# Windows PowerShell:
.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

pip install -e .
# Tip (mainland China mirror for faster peer testing):
# pip install -e . -i https://pypi.tuna.tsinghua.edu.cn/simple
```

### Run & Verify End-to-End
```bash
# 1. Run canonical generalized Runge benchmark (alpha=25, n in {8,12,16,20})
expcite run --alpha 25.0 --nodes 8,12,16,20 --out-dir runs

# 2. Trace a single metric back to its exact float, hash, and source line
expcite inspect runge.n16.lagrange_chebyshev.linf --run runs/latest --json

# 3. Audit the built-in tampered draft (catches STALE_RUN, +1 ULP typo, stale values, unanchored warning)
expcite verify examples/tampered_draft.md \
  --against runs/latest/provenance.json \
  --html-out runs/latest/audit_report.html

# 4. Auto-sync mismatched anchored values + header hash into a new file (preserves original & valid 0.037 rounding)
expcite verify examples/tampered_draft.md \
  --against runs/latest/provenance.json \
  --sync --output runs/synced_draft.md

# 5. Re-verify under --strict (flags remaining unanchored warning with exit code 1)
expcite verify runs/synced_draft.md --against runs/latest/provenance.json --strict

# 6. Compare drift between two parameter runs
expcite run --alpha 10.0 --nodes 8,12,16,20 --out-dir runs
expcite diff runs/<run_alpha25>/provenance.json runs/latest/provenance.json
```

### Interactive Demo Previews (Pre-Generated & GitHub Pages Ready)
- [`examples/index.html`](examples/index.html) — Dual-tab entry page switching seamlessly between the provenance workbench and audit diff view (auto-published to GitHub Pages via [`.github/workflows/pages.yml`](.github/workflows/pages.yml); enable under **Settings → Pages → Source: GitHub Actions**).
- [`examples/sample_report.html`](examples/sample_report.html) — Open locally in any browser to click dashed numbers in the error table and analysis paragraph.
- [`examples/sample_audit.html`](examples/sample_audit.html) — Visual red/amber/green audit diff on `examples/tampered_draft.md`.
- [`examples/broken_id_draft.md`](examples/broken_id_draft.md) — Demonstrates the safety boundary where `--sync` refuses to guess nonexistent metric IDs.

> **Reproducibility & CI Verification**: With cached wheels, building `expcite` and running end-to-end `run` + `verify` in an isolated environment completes in ~36 seconds; full cold installation on a clean machine takes ~1–2 minutes depending on PyPI network speed. Cross-platform cold-install verification (`ubuntu-latest`, Python 3.10 & 3.12) is automated in [`.github/workflows/ci.yml`](.github/workflows/ci.yml).

---

## 3. Benchmark & Verification Contract

Locked numerical conventions (reproducible bit-for-bit across Windows, macOS, and Linux):
- Function: $f(x) = \frac{1}{1 + \alpha x^2}$ on $[-1, 1]$, dense evaluation grid `np.linspace(-1.0, 1.0, 2001)`.
- Polynomial/grid order $n$ uses $n + 1$ nodes; Chebyshev nodes are ascending second-kind Chebyshev-Lobatto points $\cos(k\pi/n)$.
- 4 methods: `lagrange_equidistant` (`BarycentricInterpolator`), `lagrange_chebyshev` (`BarycentricInterpolator`), `cubic_spline` (`not-a-knot`), `pchip`.
- Signature benchmark check ($n = 16$ Chebyshev-Lobatto $L_\infty$ error):
  - $\alpha = 25.0$ (`params_hash=932d0b0337af`): `3.671e-02` (`0.036712899069`)
  - $\alpha = 10.0$ (`params_hash=4c8c6f0184b7`): `6.256e-03` (`0.006256172735`)

### CLI Exit Codes
| Code | Meaning |
|---:|---|
| `0` | Execution succeeded / audit passed (no `ERROR`; under `--strict`, also no `WARNING`) |
| `1` | Audit detected `ERROR` (`VALUE_MISMATCH`, `STALE_RUN`, `UNKNOWN_METRIC_ID`) or `WARNING` under `--strict` |
| `2` | Invalid CLI arguments, missing file, or invalid configuration |

---

## 4. Agent Harness & MCP Compatibility

Rather than tightly coupling V1 to a fast-moving preview plugin SDK, `expcite` adopts the decoupled **`Deterministic Core + JSON CLI + SKILL.md + Optional MCP`** pattern used by modern scientific Agent ecosystems (compatible with Codex, Claude Code, Gemini CLI, and DeepSeek Harness):

- **Agent Skill**: [`skills/expcite-provenance/SKILL.md`](skills/expcite-provenance/SKILL.md)
- **Optional stdio MCP Server**: [`src/expcite/mcp_server.py`](src/expcite/mcp_server.py) (`pip install -e ".[mcp]"`, launch via `python -m expcite.mcp_server`)
- **DeepSeek Harness Overlay Example**: [`adapters/dsh/cordis.patch.example.yml`](adapters/dsh/cordis.patch.example.yml) (mounts `expcite` via `@deepseek-ai/dsh-mcp-client` over `stdio`)

> **Public Ecosystem Scope Note**: Public repositories confirm `SKILL.md` + CLI and standard MCP (`stdio` / `streamable-http`) as stable cross-host extension surfaces. Where proprietary desktop framework internals have no public SDK, `expcite` intentionally targets open standards without fabricating undocumented APIs.

---

## 5. Development & Testing

```bash
pip install -e ".[dev]"
pytest -q
```

Repository layout:
```text
expcite/
├── pyproject.toml
├── src/expcite/
│   ├── schemas.py              # Pydantic v2 contracts
│   ├── core/runge.py           # Deterministic generalized Runge solver
│   ├── core/provenance.py      # Hashing, git fingerprint, cross-platform LATEST pointer
│   ├── render/plots.py         # Matplotlib + SciencePlots (no-latex, Agg)
│   ├── render/artifacts.py     # Jinja2 LaTeX/Markdown/HTML renderer
│   ├── verify/auditor.py       # Half-ULP matcher, masking, safe --sync
│   ├── cli.py                  # Typer CLI (run, inspect, verify, diff)
│   ├── mcp_server.py           # Optional FastMCP stdio server
│   └── templates/              # 6 Jinja2 templates (LaTeX, MD, report.html, audit_report.html)
├── skills/expcite-provenance/SKILL.md
├── adapters/dsh/cordis.patch.example.yml
├── examples/                   # Tampered drafts & pre-rendered offline HTML previews
└── tests/                      # Unit & end-to-end pytest suite
```

---

## 6. Thesis Dogfooding & V1.1 Security/UX Iteration Log

`expcite` was dogfooded directly during the author's own undergraduate thesis workflow (generalized Runge interpolation experiments across $\alpha = 25.0$ and $\alpha = 10.0$), auditing real Markdown/LaTeX analysis drafts and regenerated `booktabs` tables. Rather than fabricating synthetic user-study numbers, the concrete defects surfaced during dogfooding and code-security review were resolved in **V1.1**:

| Area | V1 Friction / Audit Finding | V1.1 Resolution |
|---|---|---|
| Numerical Guard & `NaN`/`Inf` | Unbounded `1e-9 * \|d_true\|` guard could inflate tolerance at large magnitudes; `NaN`/`Inf` and `-0.0` needed strict handling | Enforced Pydantic `FiniteFloat` + `allow_nan=False` JSON serialization; tightened guard to `min(1e-12 * \|d_true\|, half_ulp * 1e-3)` and normalized `-0.0` while preserving trailing-zero exponent |
| Markdown vs LaTeX Masking | Shared `%` comment rule swallowed the rest of a Markdown line after `50%`, hiding unanchored numbers; TeX `(?<!\\)%` misread `\\%` | Split masking by file extension: removed `%` comment rule for `.md`; fixed TeX comment regex to distinguish even-backslash `\\%` (comment) from odd-backslash `\%` (literal percent) |
| Offline HTML XSS Safety | `.html.j2` bypassed default `.html` autoescape and embedded raw JSON with `\| safe` | Dedicated strict `autoescape=True` Jinja2 environment for `.html.j2` and unified `\| tojson` serialization in `report.html.j2` and `audit_report.html.j2` |
| MCP Server Sandbox | Unconstrained paths and unbounded `n_list`/`eval_points` exposed local file and DoS risks | Added `--workspace-root` (`is_relative_to` enforcement), `--read-only`, `samefile` overwrite protection (also enforced in CLI `--sync`), and hard caps (`eval_points <= 50,000`, `len(n_list) <= 12`, `max(n) <= 64`) |
| Stale-Number Root Cause UX | `VALUE_MISMATCH` reported the discrepancy but required manual `diff` to tell *which* past run a stale figure came from | Added automatic reverse-lookup across sibling `runs/*/provenance.json`, pinpointing the exact historical `run_id`, `params_hash`, and parameters (`alpha`, `domain`, `n_list`) in CLI, JSON, and `audit_report.html` |

---

## 7. V2 LLM Roadmap (Offline-First V1 -> Optional Model Loop)

V1 runs 100% offline with deterministic guarantees. In V2, an optional LLM adapter can sit **above** the deterministic kernel for two tasks:
1. Natural-language parameter tuning -> validated `ExperimentConfig` JSON (`deepseek-flash`, non-thinking mode + JSON Output).
2. Generating draft analysis prose with `\expcite{id}{val}` / `<!--@expcite:id-->` anchors directly from `provenance.json`, gated by `expcite verify` before user display.

Estimated V2 full-cycle evaluation budget (200 rounds across dev, peer study, and demo ≈ 2.20M tokens total) is under ¥15 RMB at peak pricing using `deepseek-flash` as primary model.
