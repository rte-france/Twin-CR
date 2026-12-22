"""
Copyright (c) 2026, RTE (https://www.rte-france.com)
See AUTHORS.md
SPDX-License-Identifier: MPL-2.0
This file is part of Twin-CR, a platform for real-time cyber-physical
co-simulation of power systems.

Scatter plot and correlation analysis between the CPF max_lambda and the min singular value.

Usage (from the repository root):
    python trainer_agent/scripts/lambda_singular_value_correlation.py \
        --cpf-csv "cpf_contingencies copy 2.csv" \
        --singular-value-csv contingencies.csv \
        --output-plot lambda_vs_singular_value.png
"""

import argparse

import matplotlib

# matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy import stats

plt.rcParams.update({"font.size": 16, "lines.linewidth": 1.5})

OUTLIER_LAMBDA_THRESHOLD = -0.1


PREDICTOR_COLUMNS = ["min_singular_value", "l_index", "tangent_voltage_norm"]


def print_correlations(subset_name: str, contingencies: pd.DataFrame, predictor_column: str) -> None:
    singular_values = contingencies[predictor_column]
    max_lambdas = contingencies.max_lambda
    pearson_corr, pearson_p_value = stats.pearsonr(singular_values, max_lambdas)
    spearman_corr, spearman_p_value = stats.spearmanr(singular_values, max_lambdas)
    kendall_corr, _ = stats.kendalltau(singular_values, max_lambdas)
    print(
        f"{subset_name}: n={len(contingencies)} "
        f"pearson={pearson_corr:.3f}(p={pearson_p_value:.2g}) "
        f"spearman={spearman_corr:.3f}(p={spearman_p_value:.2g}) "
        f"kendall={kendall_corr:.3f}"
    )


def plot_scatter(converged_contingencies: pd.DataFrame, predictor_column: str, output_plot_path: str) -> None:
    figure, axes = plt.subplots(figsize=(8, 6))
    for component_type, color in [("line", "tab:blue"), ("group", "tab:orange"), ("transformer", "tab:green")]:
        component_contingencies = converged_contingencies[converged_contingencies.component_type == component_type]
        axes.scatter(
            component_contingencies[predictor_column],
            component_contingencies.max_lambda,
            s=14,
            alpha=0.6,
            c=color,
            label=f"{component_type} (n={len(component_contingencies)})",
        )
    # linear_fit_coefficients = np.polyfit(
    #     converged_contingencies.min_singular_value, converged_contingencies.max_lambda, 1
    # )
    # fit_x_values = np.linspace(
    #     converged_contingencies.min_singular_value.min(), converged_contingencies.min_singular_value.max(), 50
    # )
    # axes.plot(fit_x_values, np.polyval(linear_fit_coefficients, fit_x_values), "k--", lw=1, label="linear fit")
    axes.set_xlabel(predictor_column)
    axes.set_ylabel("max_lambda (CPF)")
    axes.set_title(f"CPF max_lambda vs {predictor_column} (converged)")
    axes.legend()
    axes.grid(alpha=0.3)
    plt.show()
    #figure.savefig(output_plot_path, dpi=130, bbox_inches="tight")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--cpf-csv", default="cpf_contingencies copy 10.csv")
    parser.add_argument("--singular-value-csv", default="contingencies.csv")
    parser.add_argument("--output-plot", default="lambda_vs_singular_value.png")
    arguments = parser.parse_args()

    cpf_contingencies = pd.read_csv(arguments.cpf_csv)
    singular_value_contingencies = pd.read_csv(arguments.singular_value_csv)
    merged_contingencies = cpf_contingencies.merge(
        singular_value_contingencies[["id", "min_singular_value", "l_index"]], on="id", how="inner"
    )
    print(
        f"cpf={len(cpf_contingencies)} singular_value={len(singular_value_contingencies)} "
        f"merged={len(merged_contingencies)}"
    )

    converged_contingencies = merged_contingencies[merged_contingencies.converged].dropna(
        subset=PREDICTOR_COLUMNS
    )
    # converged_contingencies = merged_contingencies
    print(f"not converged (dropped): {(~merged_contingencies.converged).sum()}")

    for predictor_column in PREDICTOR_COLUMNS:
        print(f"--- max_lambda vs {predictor_column} ---")
        print_correlations("all converged", converged_contingencies, predictor_column)
        for component_type, component_contingencies in converged_contingencies.groupby("component_type"):
            print_correlations(component_type, component_contingencies, predictor_column)
        # print_correlations(
        #     f"max_lambda>{OUTLIER_LAMBDA_THRESHOLD} (outliers dropped)",
        #     converged_contingencies[converged_contingencies.max_lambda > OUTLIER_LAMBDA_THRESHOLD],
        #     predictor_column,
        # )
        plot_scatter(converged_contingencies, predictor_column, arguments.output_plot)
    # print(f"plot saved to {arguments.output_plot}")


if __name__ == "__main__":
    main()
