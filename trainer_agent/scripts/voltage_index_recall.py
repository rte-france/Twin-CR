"""
Copyright (c) 2026, RTE (https://www.rte-france.com)
See AUTHORS.md
SPDX-License-Identifier: MPL-2.0
This file is part of Twin-CR, a platform for real-time cyber-physical
co-simulation of power systems.

How well a voltage stability index flags the cases whose CPF ``max_lambda`` is the smallest (recall@k).

For each index, the cases are ranked from the most to the least critical. If the CPF is only run on the ``m`` most
critical cases, the recall is the fraction of the ``K`` truly weakest cases (smallest ``max_lambda``) among them.
``m_for_full_recall`` is the number of cases to run to catch all ``K`` weakest ones.

Evaluated cases: the power flow and the CPF converged. A case whose power flow diverges has no index, it is flagged
whatever the index (reported as ``auto-flagged``, not counted in the ranking). A converged power flow whose index could
not be computed (NaN) is ranked as the most critical, since nothing rules it out.

Usage (from the repository root), with the CSV written by ``cpf_contingency_finder.py`` (it contains the indices):
    python trainer_agent/scripts/voltage_index_recall.py --cpf-csv cpf_contingencies.csv \
        [--baseline-csv contingencies.csv]   # pandapower indices (min_singular_value, l_index...), by id; default contingencies.csv, 'none' to skip
"""

import argparse

import numpy as np
import pandas as pd
from scipy import stats

# index column -> True if a larger value means a weaker case, False if a smaller one does
INDEX_LARGER_IS_WEAKER = {
    "tangent_voltage_norm": True,
    "tangent_voltage_max": True,
    "excited_eigenvalue": False,
    "min_eigenvalue": False,
    "lambda_estimate": False,
    "lambda_estimate_min": False,
    "min_singular_value": False,  # baseline CSV
    "l_index": True,              # baseline CSV
}

DEFAULT_TOP_K = [10, 20, 50]
DEFAULT_BUDGET_FACTORS = [1, 2, 3, 5]  # flagged cases m = factor * K


def case_kind(cases: pd.DataFrame) -> pd.Series:
    """branch / load_group / generator_group, from the ``kind`` column or, for older CSVs, from the id and type."""
    if "kind" in cases:
        return cases["kind"]
    is_group = cases["component_type"] == "group"
    return pd.Series(np.where(~is_group, "branch", np.where(cases["id"].str.startswith("gen"), "generator_group",
                                                            "load_group")), index=cases.index)


def criticality(cases: pd.DataFrame, index_column: str) -> pd.Series:
    """Larger = more critical (rank-comparable); NaN (index not computed) = the most critical."""
    values = cases[index_column].astype(float)
    score = values if INDEX_LARGER_IS_WEAKER[index_column] else -values
    return score.fillna(np.inf)


def recall_table(evaluated: pd.DataFrame, index_columns, top_k_values, budget_factors) -> pd.DataFrame:
    rows = []
    true_rank = evaluated["max_lambda"].rank(method="first")  # 1 = weakest
    for index_column in index_columns:
        # random tie-break by position (stable sort), so that tied scores do not favour a particular case
        flagged_rank = criticality(evaluated, index_column).rank(method="first", ascending=False)
        for top_k in top_k_values:
            if top_k > len(evaluated):
                continue
            weakest = true_rank <= top_k
            row = {"index": index_column, "K": top_k, "m_for_full_recall": int(flagged_rank[weakest].max())}
            for factor in budget_factors:
                budget = factor * top_k
                row[f"recall@{factor}K"] = (flagged_rank[weakest] <= budget).mean()
            rows.append(row)
    return pd.DataFrame(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--cpf-csv", default="cpf_contingencies copy 10.csv")
    parser.add_argument("--baseline-csv", default="contingencies.csv",
                        help="CSV with id and the pandapower indices (min_singular_value, l_index); 'none' to skip")
    parser.add_argument("--top-k", type=int, nargs="+", default=DEFAULT_TOP_K)
    parser.add_argument("--budget-factors", type=int, nargs="+", default=DEFAULT_BUDGET_FACTORS)
    parser.add_argument("--output-csv", default=None, help="write the recall tables to this CSV")
    arguments = parser.parse_args()

    cases = pd.read_csv(arguments.cpf_csv)
    if arguments.baseline_csv.lower() != "none":
        baseline = pd.read_csv(arguments.baseline_csv)
        baseline_index_columns = [column for column in baseline if column in INDEX_LARGER_IS_WEAKER]
        already_present_columns = [column for column in baseline_index_columns if column in cases]
        cases = cases.drop(columns=already_present_columns).merge(
            baseline[["id"] + baseline_index_columns], on="id", how="left"
        )
    cases["kind"] = case_kind(cases)
    if "pf_converged" not in cases:
        cases["pf_converged"] = cases["converged"]  # older CSV: a diverged power flow and CPF are not told apart
    index_columns = [column for column in INDEX_LARGER_IS_WEAKER if column in cases]
    if not any(column in index_columns for column in ("tangent_voltage_norm", "min_eigenvalue")):
        raise SystemExit(f"{arguments.cpf_csv} has no voltage index column: rerun cpf_contingency_finder.py")

    evaluated_cases = cases[cases["pf_converged"] & cases["converged"]]
    print(f"{len(cases)} cases: {(~cases['pf_converged']).sum()} auto-flagged (power flow diverged), "
          f"{(cases['pf_converged'] & ~cases['converged']).sum()} with a CPF failure (ignored), "
          f"{len(evaluated_cases)} evaluated")

    slices = [("all", evaluated_cases)] + [(kind, group) for kind, group in evaluated_cases.groupby("kind")]
    tables = []
    pd.set_option("display.width", 200)
    for slice_name, slice_cases in slices:
        print(f"\n=== {slice_name}: {len(slice_cases)} cases (random flagging would give recall@mK = m/{len(slice_cases)}) ===")
        for index_column in index_columns:
            valid = slice_cases[index_column].replace([np.inf, -np.inf], np.nan).notna()
            if valid.sum() > 2:
                rho = stats.spearmanr(criticality(slice_cases[valid], index_column), -slice_cases[valid]["max_lambda"])[0]
                print(f"  spearman(criticality, -max_lambda) {index_column:>22}: {rho:+.3f}  (n={valid.sum()})")
        table = recall_table(slice_cases, index_columns, arguments.top_k, arguments.budget_factors)
        if table.empty:
            print("  (fewer cases than the smallest K)")
            continue
        print(table.round(2).to_string(index=False))
        tables.append(table.assign(slice=slice_name))
    if arguments.output_csv and tables:
        pd.concat(tables).to_csv(arguments.output_csv, index=False)
        print(f"\nwritten to {arguments.output_csv}")


if __name__ == "__main__":
    main()
