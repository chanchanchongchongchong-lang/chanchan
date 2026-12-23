---
name: expcite-provenance
description: Run deterministic numerical interpolation benchmarks, emit citation-grade provenance.json + LaTeX macros/tables + interactive HTML reports, and verify scientific manuscripts against experimental results.
compatibility:
  - codex
  - claude-code
  - deepseek-harness
  - gemini-cli
---

# expcite: Citation-Grade Numerical Provenance Skill

Use this skill whenever the user wants to run a numerical experiment, export reproducible figures and LaTeX tables, trace a manuscript number back to its experimental run, or audit a Markdown/LaTeX draft for hallucinated or stale numerical claims.

## Hard Anti-Hallucination Rules
1. **Never fabricate, estimate, or mentally compute experimental error metrics.** Always execute `expcite run` and read exact values from `provenance.json` or `expcite inspect --json`.
2. **Never hand-copy numbers into LaTeX tables.** Use the generated `table_errors.tex` and `metrics_macros.tex` (`\expciteval{<metric_id>}`).
3. **Every numerical claim in narrative prose must carry an explicit anchor**:
   - Markdown: `3.671e-02<!--@expcite:runge.n16.lagrange_chebyshev.linf-->`
   - LaTeX: `\expcite{runge.n16.lagrange_chebyshev.linf}{$3.671 \times 10^{-2}$}`
4. **Mandatory verification gate**: After creating or editing any `.md` or `.tex` draft that cites experimental numbers, you MUST run `expcite verify <draft> --against runs/latest/provenance.json --json`. If exit code is `1`, inspect every `ERROR` finding before reporting to the user.
5. **Safety boundary on `--sync`**: `--sync` only refreshes mismatched values for valid `metric_id`s and updates header hashes while preserving legitimate Half-ULP rounded values. It intentionally refuses to guess or overwrite `UNKNOWN_METRIC_ID` entries.

## Standard CLI Contract (JSON + Exit Codes)
```bash
# 1. Run experiment and emit provenance.json, figures, LaTeX table/macros, drafts, and report.html
expcite run --alpha 25.0 --nodes 8,12,16,20 --out-dir runs --json

# 2. Trace any metric by exact ID or prefix
expcite inspect runge.n16.lagrange_chebyshev.linf --run runs/latest --json

# 3. Audit a manuscript (exit 0=pass, 1=error/strict-warning, 2=bad input)
expcite verify draft.md --against runs/latest/provenance.json --html-out runs/latest/audit_report.html --json

# 4. Sync stale/mismatched anchored values to a new file (preserves original)
expcite verify draft.md --against runs/latest/provenance.json --sync --output draft_synced.md --json

# 5. Diff two experiment runs
expcite diff runs/<run_a>/provenance.json runs/<run_b>/provenance.json --json
```
