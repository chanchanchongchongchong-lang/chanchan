<!-- @expcite-meta: {"run_id": "20261223T000000Z_932d0b", "params_hash": "932d0b0337af"} -->
# Broken Metric ID Draft (Safety Boundary Fixture)

This fixture verifies that `expcite verify` flags nonexistent metric IDs as `ERROR` (`UNKNOWN_METRIC_ID`) and that `--sync` refuses to guess or silently alter unknown identifiers:

- Valid metric (PASS): 3.671e-02<!--@expcite:runge.n16.lagrange_chebyshev.linf-->
- Nonexistent metric ID (ERROR, must NOT be guessed by `--sync`): 1.234e-02<!--@expcite:runge.n16.chebyshev_typo.linf-->
