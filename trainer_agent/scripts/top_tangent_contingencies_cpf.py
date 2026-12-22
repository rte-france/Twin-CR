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
2. CPF: only the ``--top-count`` largest norms of each kind (branch, load group, generator group), or of all the kinds
   together with ``--top-overall``, go through the continuation power flow, which gives ``max_lambda`` (the smaller, the closer to voltage collapse).

Cases whose power flow diverges after the contingency have no index: they are already collapsed, so they are listed apart
and do not take a place in the ranking. A converged power flow whose index could not be computed is ranked first, since
nothing rules it out (as in voltage_index_recall.py).

3. Worst case (optional, ``--send-to-game-master`` to send it, otherwise the DSL command is only printed): the case of
   the smallest ``max_lambda`` is applied (branch opened, or fixed ``INCREASE_LOAD_PERCENT`` increase of the elements of
   a group), then all the loads are increased by ``max_lambda`` * ``MAX_LOAD_INCREASE_FRACTION`` (times
   ``--lambda-fraction``, as the nose itself has no power flow solution), the generators following as in the CPF. The
   network is read from a file or from the Game Master (``--from-game-master``). Not available with
   ``--nearby-loads-only``, where the CPF increases only some of the loads.

Usage (from the repository root, ``COORDINATES_FILE`` is needed by the clusters, see clusters.py):
    python trainer_agent/scripts/top_tangent_contingencies_cpf.py network.iidm [--top-count 5] [--voltage-thresh 300] \
        [--n-jobs 10] [--nearby-loads-only] [--output-csv top_contingencies.csv]
    python trainer_agent/scripts/top_tangent_contingencies_cpf.py --from-game-master --send-to-game-master
"""

import argparse
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from cpf_contingency_finder import (BRANCH_KIND, GENERATOR_GROUP_KIND, INCREASE_LOAD_PERCENT, LOAD_GROUP_KIND,
                                    CpfContingencyFinder)
from generation_dispatch import MAX_LOAD_INCREASE_FRACTION, read_generators
from scripts.increase_all_loads import (build_dsl_command, get_connected_loads, get_generator_setpoints, load_network,
                                        send_dsl_command)
from scripts.voltage_index_recall import criticality

RANKING_INDEX = "tangent_voltage_norm"
DISPLAYED_COLUMNS = ["kind", "screening_rank", RANKING_INDEX, "max_lambda", "converged", "weak_bus"]


def select_most_dangerous(screened_cases: pd.DataFrame, top_count: int, rank_overall: bool = False) -> pd.DataFrame:
    """The ``top_count`` cases of the largest ``tangent_voltage_norm`` of each kind (among the cases whose power flow
    converged), with their ``screening_rank`` in their kind (1 = most dangerous). With ``rank_overall``, the
    ``top_count`` cases of all the kinds together, ranked across the kinds."""
    ranked_cases = screened_cases[screened_cases["pf_converged"]].copy()
    ranked_cases["danger"] = criticality(ranked_cases, RANKING_INDEX)
    ranked_cases = ranked_cases.sort_values("danger", ascending=False, kind="stable")
    if rank_overall:
        ranked_cases["screening_rank"] = np.arange(1, len(ranked_cases) + 1)
    else:
        ranked_cases["screening_rank"] = ranked_cases.groupby("kind").cumcount() + 1
    return ranked_cases[ranked_cases["screening_rank"] <= top_count].drop(columns="danger")


def select_worst_case(cpf_results: pd.DataFrame) -> pd.Series:
    """The case of the smallest ``max_lambda`` among those whose CPF converged (a CPF failure says nothing on the margin)."""
    converged_cases = cpf_results[cpf_results["converged"]]
    if converged_cases.empty:
        raise SystemExit("no case with a converged CPF")
    worst_case_id = converged_cases["max_lambda"].idxmin()
    return cpf_results.loc[worst_case_id]


def build_worst_case_dsl(network, worst_case: pd.Series, element_ids, load_increase_percent: float, duration_seconds: int) -> str:
    """DSL command applying the case, then increasing all the loads by ``load_increase_percent`` with the generators
    following. A load of a group case gets one single change (group increase and general increase compounded), and the
    wind / solar generators of a group case are set to their increased power (they are not controllable, so the other
    generators compensate it), so that no load or generator is changed by two lines of the command."""
    loads = get_connected_loads(network)
    generators = read_generators(network)
    # The CPF only models the loads of the main synchronous component (the others, e.g. HVDC links, are not in ANDES):
    # the generators follow these alone, so that the DSL dispatch is the CPF one.
    bus_component = network.get_buses(attributes=["synchronous_component"])["synchronous_component"]
    load_bus_ids = network.get_loads(attributes=["bus_id"])["bus_id"].reindex(loads.index)
    dispatched_p0_mw = loads["p0"].where(load_bus_ids.map(bus_component) == 0, 0.0)
    group_fraction = INCREASE_LOAD_PERCENT / 100.
    load_factor = pd.Series(1 + load_increase_percent / 100., index=loads.index)
    group_generator_setpoints = {}
    group_added_generation_mw = 0.0
    group_load_increase_mw = 0.0
    contingency_command = ""

    if worst_case["kind"] == BRANCH_KIND:
        contingency_command = f'open {worst_case["component_type"]} "{worst_case.name}";\n'
    elif worst_case["kind"] == LOAD_GROUP_KIND:
        group_load_ids = loads.index.intersection(element_ids)
        load_factor[group_load_ids] *= 1 + group_fraction
        # Same two steps as CpfRunner._increase_loads then dispatch_targets: the generators first follow the group
        # increase (total load = base load), then the general increase from the resulting state (total load = base load
        # + group increase). A single dispatch would cap the aggregated generators differently.
        group_increase_mw = dispatched_p0_mw[group_load_ids].sum() * group_fraction
        group_step_setpoints = get_generator_setpoints(generators, group_increase_mw, dispatched_p0_mw.sum())
        generators.loc[list(group_step_setpoints), "target_p"] = list(group_step_setpoints.values())
        group_generator_setpoints = group_step_setpoints
        group_load_increase_mw = group_increase_mw
    elif worst_case["kind"] == GENERATOR_GROUP_KIND:
        group = generators.loc[generators.index.intersection(element_ids)]
        group = group[group["connected"]]
        increased_p_mw = np.minimum(group["target_p"] * (1 + group_fraction), group["max_p"])
        group_added_generation_mw = float((increased_p_mw - group["target_p"]).sum())
        generators.loc[group.index, "target_p"] = increased_p_mw
        group_generator_setpoints = increased_p_mw.to_dict()
    else:
        raise ValueError(f"cannot apply a case of kind {worst_case['kind']}")

    base_load_mw = dispatched_p0_mw.sum()
    total_load_mw = base_load_mw + group_load_increase_mw  # load the generators have already followed
    load_increase_mw = (dispatched_p0_mw * load_factor).sum() - total_load_mw - group_added_generation_mw
    dispatch_setpoints_mw = get_generator_setpoints(generators, load_increase_mw, total_load_mw)
    if worst_case["kind"] == LOAD_GROUP_KIND:  # the second step starts from the first one: it wins
        generator_setpoints_mw = {**group_generator_setpoints, **dispatch_setpoints_mw}
    else:  # wind / solar of a generator group are fixed
        generator_setpoints_mw = {**dispatch_setpoints_mw, **group_generator_setpoints}
    percent_by_load = ((load_factor - 1) * 100).to_dict()
    return contingency_command + build_dsl_command(list(loads.index), generator_setpoints_mw, load_increase_percent,
                                                   duration_seconds, percent_by_load)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--network_path", help="iidm / xiidm file", default="temp copy.xiidm")
    parser.add_argument("--from-game-master", action="store_true", help="read the network from the Game Master instead")
    parser.add_argument("--iidm-url", default="http://localhost:8083/iidm")
    parser.add_argument("--top-count", type=int, default=5, help="cases per kind that go through the CPF")
    parser.add_argument("--top-overall", action="store_true",
                        help="--top-count is the number of cases going through the CPF in total, whatever their kind "
                             "(default: --top-count per kind)")
    parser.add_argument("--voltage-thresh", type=float, default=300,
                        help="only the branches above this nominal voltage (kV) are contingencies, 0 for all")
    parser.add_argument("--n-jobs", type=int, default=10)
    parser.add_argument("--nearby-loads-only", action="store_true",
                        help="a branch outage increases only the loads close to it, a group only its own elements "
                             "(default: all the loads increase)")
    parser.add_argument("--output-csv", default="top_tangent_contingencies_cpf.csv")
    parser.add_argument("--lambda-fraction", type=float, default=1.0,
                        help="fraction of the worst case's max_lambda by which the loads are increased")
    parser.add_argument("--duration", type=int, default=60, help="seconds of the linear ramp of the load increase")
    parser.add_argument("--send-to-game-master", action="store_true",
                        help="send the worst case and the load increase as a DSL command (default: only print it)")
    parser.add_argument("--game-master-url", default=f"http://localhost:{os.getenv('DSL_SERVER_PORT', '8000')}")
    arguments = parser.parse_args()
    if arguments.send_to_game_master and arguments.nearby_loads_only:
        parser.error("--send-to-game-master is not available with --nearby-loads-only")

    load_dotenv()
    network = load_network(None if arguments.from_game_master else arguments.network_path, arguments.iidm_url)
    finder = CpfContingencyFinder(network, n_jobs=arguments.n_jobs,
                                  increase_nearby_loads_only=arguments.nearby_loads_only)

    cases = finder.build_cases(arguments.voltage_thresh)
    screened_cases = finder.run_cases(cases, run_cpf=False)
    diverged_cases = screened_cases[~screened_cases["pf_converged"]]
    print(f"{len(screened_cases)} cases screened, {len(diverged_cases)} with a diverged power flow "
          f"(collapsed, not ranked): {list(diverged_cases.index)}")

    most_dangerous_cases = select_most_dangerous(screened_cases, arguments.top_count, arguments.top_overall)
    case_by_id = {case_id: (kind, case_id, element_ids) for kind, case_id, element_ids in cases}
    cpf_results = finder.run_cases([case_by_id[case_id] for case_id in most_dangerous_cases.index], run_cpf=True)

    cpf_results["screening_rank"] = most_dangerous_cases["screening_rank"]
    cpf_results = cpf_results.sort_values(["kind", "max_lambda"])
    cpf_results.to_csv(arguments.output_csv)

    pd.set_option("display.width", 200)
    print(cpf_results[DISPLAYED_COLUMNS].to_string())
    print(f"written to {arguments.output_csv}")

    if arguments.nearby_loads_only:
        return
    worst_case = select_worst_case(cpf_results)
    load_increase_percent = worst_case["max_lambda"] * MAX_LOAD_INCREASE_FRACTION * 100 * arguments.lambda_fraction
    print(f"\nWorst case: {worst_case.name} ({worst_case['kind']}), max_lambda={worst_case['max_lambda']:.4f}: "
          f"loads increased by {load_increase_percent:.2f}%, weak bus: {worst_case.weak_bus}")
    dsl_command = build_worst_case_dsl(network, worst_case, case_by_id[worst_case.name][2], load_increase_percent,
                                       arguments.duration)
    print(dsl_command)
    if arguments.send_to_game_master:
        response = send_dsl_command(arguments.game_master_url, dsl_command)
        print(response.status_code, response.text)


if __name__ == "__main__":
    main()
