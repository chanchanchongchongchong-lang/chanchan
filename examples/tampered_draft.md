<!-- @expcite-meta: {"run_id": "20261223T000000Z_4c8c6f", "params_hash": "4c8c6f0184b7"} -->
# Tampered Generalized Runge Draft (Demo Fixture)

This demo manuscript is intentionally seeded with realistic scientific writing errors for `expcite verify` (evaluated against the canonical `alpha = 25.0`, `n_list = [8, 12, 16, 20]` run):

1. **Legitimate Half-ULP rounding (should PASS and be preserved by `--sync`)**: At $n = 16$, Chebyshev-Lobatto interpolation achieves an $L_\infty$ error of approximately 0.037<!--@expcite:runge.n16.lagrange_chebyshev.linf-->.
2. **Last-digit manual transcription typo (+1 ULP, should FAIL `VALUE_MISMATCH`)**: Reporting the same metric at 4 significant figures as 3.672e-02<!--@expcite:runge.n16.lagrange_chebyshev.linf--> exceeds the Half-ULP tolerance.
3. **Stale value left over from an earlier `alpha = 10.0` run (should FAIL `VALUE_MISMATCH`, paired with stale header hash `STALE_RUN`)**: The Chebyshev-Lobatto $L_\infty$ error at $n = 16$ was still listed as 6.256e-03<!--@expcite:runge.n16.lagrange_chebyshev.linf--> while the $n = 20$ equidistant error remained 1.234e+00<!--@expcite:runge.n20.lagrange_equidistant.linf-->.
4. **Unanchored numerical claim (should emit `UNANCHORED_NUMBER` WARNING; fails only under `--strict`)**: An informal note claimed that boundary error dropped to 1.482e-03 without linking to any provenance record.
