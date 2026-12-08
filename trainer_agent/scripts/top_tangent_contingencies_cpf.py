"""
Copyright (c) 2026, RTE (https://www.rte-france.com)
See AUTHORS.md
SPDX-License-Identifier: MPL-2.0
This file is part of Twin-CR, a platform for real-time cyber-physical
co-simulation of power systems.

Screen every contingency with the tangent voltage norm, then run the CPF on the most dangerous ones of each kind.

1. Screening: for every branch outage (lines and transformers), load group increase and wind / solar generator group
   increase, the power flow and ``tangent_voltage_norm`` (see andes_voltage_indices.py) are computed, without any CPF.
   The larger the norm, the more strongly the voltages react to the stress of the case, i.e. the closer the nose.
2. CPF: only the ``--top-count`` largest norms of each kind (branch, load group, generator group) go through the
   continuation power flow, which gives ``max_lambda`` (the smaller, the closer to voltage collapse).

Cases whose power flow diverges after the contingency have no index: they are already collapsed, so they are listed apart
and do not take a place in the ranking. A converged power flow whose index could not be computed is ranked first, since
nothing rules it out (as in voltage_index_recall.py).

Usage (from the repository root, ``COORDINATES_FILE`` is needed by the clusters, see clusters.py):
    python trainer_agent/scripts/top_tangent_contingencies_cpf.py network.iidm [--top-count 5] [--voltage-thresh 300] \
        [--n-jobs 10] [--nearby-loads-only] [--output-csv top_contingencies.csv]
"""

import argparse
import sys
from pathlib import Path

import pandas as pd
import pypowsybl as ps
from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from cpf_contingency_finder import CpfContingencyFinder
from scripts.voltage_index_recall import criticality

RANKING_INDEX = "tangent_voltage_norm"
DISPLAYED_COLUMNS = ["kind", "screening_rank", RANKING_INDEX, "max_lambda", "converged", "weak bus"]


def select_most_dangerous(screened_cases: pd.DataFrame, top_count: int) -> pd.DataFrame:
    """The ``top_count`` cases of the largest ``tangent_voltage_norm`` of each kind (among the cases whose power flow
    converged), with their ``screening_rank`` in their kind (1 = most dangerous)."""
    ranked_cases = screened_cases[screened_cases["pf_converged"]].copy()
    ranked_cases["danger"] = criticality(ranked_cases, RANKING_INDEX)
    ranked_cases = ranked_cases.sort_values("danger", ascending=False, kind="stable")
    ranked_cases["screening_rank"] = ranked_cases.groupby("kind").cumcount() + 1
    return ranked_cases[ranked_cases["screening_rank"] <= top_count].drop(columns="danger")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--network_path", help="iidm / xiidm file", default="temp copy.xiidm")
    parser.add_argument("--top-count", type=int, default=5, help="cases per kind that go through the CPF")
    parser.add_argument("--voltage-thresh", type=float, default=300,
                        help="only the branches above this nominal voltage (kV) are contingencies, 0 for all")
    parser.add_argument("--n-jobs", type=int, default=10)
    parser.add_argument("--nearby-loads-only", action="store_true",
                        help="a branch outage increases only the loads close to it, a group only its own elements "
                             "(default: all the loads increase)")
    parser.add_argument("--output-csv", default="top_tangent_contingencies_cpf.csv")
    arguments = parser.parse_args()

    load_dotenv()
    network = ps.network.load(arguments.network_path)
    finder = CpfContingencyFinder(network, n_jobs=arguments.n_jobs,
                                  increase_nearby_loads_only=arguments.nearby_loads_only)

    cases = finder.build_cases(arguments.voltage_thresh)
    screened_cases = finder.run_cases(cases, run_cpf=False)
    diverged_cases = screened_cases[~screened_cases["pf_converged"]]
    print(f"{len(screened_cases)} cases screened, {len(diverged_cases)} with a diverged power flow "
          f"(collapsed, not ranked): {list(diverged_cases.index)}")

    most_dangerous_cases = select_most_dangerous(screened_cases, arguments.top_count)
    case_by_id = {case_id: (kind, case_id, element_ids) for kind, case_id, element_ids in cases}
    cpf_results = finder.run_cases([case_by_id[case_id] for case_id in most_dangerous_cases.index], run_cpf=True)

    cpf_results["screening_rank"] = most_dangerous_cases["screening_rank"]
    cpf_results = cpf_results.sort_values(["kind", "max_lambda"])
    cpf_results.to_csv(arguments.output_csv)

    pd.set_option("display.width", 200)
    print(cpf_results[DISPLAYED_COLUMNS].to_string())
    print(f"written to {arguments.output_csv}")


if __name__ == "__main__":
    main()
