"""Publication-grade Matplotlib + SciencePlots (no-latex) figure generator."""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # Must be called before importing pyplot

import matplotlib.pyplot as plt
import scienceplots  # noqa: F401  # Registers 'science' and 'no-latex' styles

from expcite.core.runge import CurveData
from expcite.schemas import METHOD_LABELS, ExperimentConfig

METHOD_STYLE: dict[str, dict[str, str]] = {
    "lagrange_equidistant": {"color": "#D62728", "marker": "o", "linestyle": "--"},
    "lagrange_chebyshev": {"color": "#1F77B4", "marker": "s", "linestyle": "-"},
    "cubic_spline": {"color": "#2CA02C", "marker": "^", "linestyle": "-."},
    "pchip": {"color": "#9467BD", "marker": "D", "linestyle": ":"},
}


def render_runge_figures(
    config: ExperimentConfig,
    curves: CurveData,
    run_dir: Path,
) -> dict[str, Path]:
    """Render two-panel Runge interpolation + error convergence figure in PNG, SVG, and PDF."""
    run_dir.mkdir(parents=True, exist_ok=True)
    png_path = run_dir / "fig_runge_convergence.png"
    svg_path = run_dir / "fig_runge_convergence.svg"
    pdf_path = run_dir / "fig_runge_convergence.pdf"

    n_max = config.n_list[-1]

    with plt.style.context(["science", "no-latex"]):
        # Explicitly override rcParams INSIDE the style context to avoid missing Times warnings
        plt.rcParams.update(
            {
                "font.family": "serif",
                "font.serif": ["DejaVu Serif"],
                "mathtext.fontset": "stix",
                "pdf.fonttype": 42,
                "ps.fonttype": 42,
                "axes.grid": True,
                "grid.alpha": 0.25,
                "grid.linestyle": "--",
            }
        )

        fig, (ax_fit, ax_err) = plt.subplots(1, 2, figsize=(9.6, 3.9), dpi=180)

        # Panel A: Interpolation curves vs exact Runge function at highest n
        ax_fit.plot(
            curves.x_eval,
            curves.y_true,
            color="#111111",
            linewidth=2.0,
            label=rf"Exact $f(x) = 1/(1+{config.alpha:g}x^2)$",
            zorder=5,
        )
        for method in config.methods:
            st = METHOD_STYLE.get(method, {"color": "#333333", "marker": "o", "linestyle": "-"})
            y_pred = curves.predictions[n_max][method]
            ax_fit.plot(
                curves.x_eval,
                y_pred,
                color=st["color"],
                linestyle=st["linestyle"],
                linewidth=1.35,
                label=METHOD_LABELS.get(method, method),
            )

        ax_fit.set_title(rf"(a) Interpolation Curves ($n = {n_max}$, $\alpha = {config.alpha:g}$)")
        ax_fit.set_xlabel(r"$x$")
        ax_fit.set_ylabel(r"$f(x)$")
        ax_fit.set_ylim(-0.6, 1.55)
        ax_fit.legend(loc="upper center", fontsize=7.5, frameon=True, framealpha=0.92)

        # Panel B: L_inf error convergence on log scale
        for method in config.methods:
            st = METHOD_STYLE.get(method, {"color": "#333333", "marker": "o", "linestyle": "-"})
            ax_err.semilogy(
                config.n_list,
                curves.linf_by_method[method],
                color=st["color"],
                marker=st["marker"],
                linestyle=st["linestyle"],
                linewidth=1.5,
                markersize=5.0,
                label=METHOD_LABELS.get(method, method),
            )

        ax_err.set_title(rf"(b) $L_\infty$ Error Convergence ($\alpha = {config.alpha:g}$)")
        ax_err.set_xlabel(r"Polynomial / Grid Order $n$")
        ax_err.set_ylabel(r"$L_\infty$ Error (log scale)")
        ax_err.set_xticks(config.n_list)
        ax_err.legend(loc="best", fontsize=7.5, frameon=True, framealpha=0.9)

        fig.tight_layout(pad=1.2)
        fig.savefig(png_path, dpi=200, bbox_inches="tight")
        fig.savefig(svg_path, bbox_inches="tight")
        fig.savefig(pdf_path, bbox_inches="tight")
        plt.close(fig)

    return {
        "figure_convergence_png": png_path,
        "figure_convergence_svg": svg_path,
        "figure_convergence_pdf": pdf_path,
    }
