"""
Copyright (c) 2026, RTE (https://www.rte-france.com)
See AUTHORS.md
SPDX-License-Identifier: MPL-2.0
This file is part of Twin-CR, a platform for real-time cyber-physical
co-simulation of power systems.

Which generators can relieve an overload after a branch outage, and how much redispatch it takes.

For one outage, finds the overloaded lines and transformers with a DC power flow, then for each of them:
  1. computes the sensitivity of the branch flow to an injection at every generator (PTDF, relative to the slack),
  2. pairs the best generator to lower with the best one to raise, step by step, until the overload is gone.
With a single constraint and a balanced redispatch, this pairing gives the minimum total MW. Other branches are NOT
monitored (nor the other overloaded ones), so the real minimum can only be higher.

Run from the repository root (--par defaults to the PAR_FILE environment variable):
    python trainer_agent/scripts/redispatch_sensitivities.py \
        --network_file ../examples/scenario_MQIS_NB/scenario_MQIS_NB.iidm \
        --par ../examples/scenario_MQIS_NB/scenario_MQIS_NB.par --outage CIROLL62LOGES
"""

import argparse
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pandapower as pp
import pypowsybl as ps
import scipy.sparse as sp
import scipy.sparse.linalg as spla
from pandapower.pypower.idx_brch import PF, RATE_A
from pandapower.pypower.idx_bus import BUS_TYPE, NONE, REF
from pandapower.pypower.makeBdc import makeBdc

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import contingency_finder
from add_governor_kgover import read_governor_kgover
from opf import fcr

# Geographic clusters are only used for group contingencies, and need COORDINATES_FILE
contingency_finder.get_clusters = lambda cluster_count: pd.DataFrame(columns=["substation_id", "group"])

# Same values as in opf.pp_opf: fraction of max_p_mw per minute (time divided by 60 below, as there)
RAMP_BY_TYPE = {"hydro": 0.5, "nuclear": 0.03, "thermal": 0.08, "naturalgas": 0.08, "biomass": 0.03}


def branch_sensitivities(pp_net, branch_name):
    """Flow (MW), limit (MW) and d(flow)/d(injection at each generator) of a line or transformer."""
    ppc = pp_net._ppc
    bus_data, branch_data = ppc["bus"], ppc["branch"].real
    bus_susceptance, branch_susceptance = makeBdc(bus_data, branch_data)[:2]
    non_reference_buses = np.flatnonzero((bus_data[:, BUS_TYPE] != REF) & (bus_data[:, BUS_TYPE] != NONE))

    for table, (first_row, _) in pp_net._pd2ppc_lookups["branch"].items():
        positions = np.flatnonzero(pp_net[table]["name"].values == branch_name) if table in ("line", "trafo") else []
        if len(positions):
            branch_row = first_row + positions[0]
            break
    else:
        raise ValueError(f"Unknown branch: {branch_name}")

    reduced_bus_susceptance = sp.csc_matrix(bus_susceptance.real[non_reference_buses][:, non_reference_buses].T)
    branch_row_susceptance = np.asarray(branch_susceptance.real[branch_row, non_reference_buses].todense()).ravel()
    sensitivity_by_bus = np.zeros(len(bus_data))
    sensitivity_by_bus[non_reference_buses] = spla.spsolve(reduced_bus_susceptance, branch_row_susceptance)

    generator_buses = pp_net._pd2ppc_lookups["bus"][pp_net.gen["bus"].values]
    return branch_data[branch_row, PF], branch_data[branch_row, RATE_A], sensitivity_by_bus[generator_buses]


def overloaded_branch_names(pp_net):
    """Lines and transformers above their limit in the latest DC power flow, most loaded first."""
    loading_by_name = {}
    for table in ("line", "trafo"):
        loading = pp_net[f"res_{table}"]["loading_percent"]
        limit = pp_net[table]["max_loading_percent"]
        for index in loading.index[(limit > 0) & (loading > limit)]:
            loading_by_name[pp_net[table].at[index, "name"]] = loading[index] / limit[index]
    return sorted(loading_by_name, key=loading_by_name.get, reverse=True)


def redispatch_bounds(pp_net, initial_generation, available_time):
    """MW each generator can go up and down, with the same rules as opf.pp_opf."""
    max_generation, min_generation = pp_net.gen["max_p_mw"].copy(), pp_net.gen["min_p_mw"].copy()
    if available_time is not None:
        ramp_range = pp_net.gen["max_p_mw"] * pp_net.gen["type"].map(RAMP_BY_TYPE) * available_time / 60
        max_generation = np.fmin(max_generation, initial_generation + ramp_range)
        min_generation = np.fmax(min_generation, initial_generation - ramp_range)
    is_renewable = pp_net.gen["type"].isin(["solar", "wind"])
    max_generation[is_renewable] = initial_generation[is_renewable]

    is_movable = (pp_net.gen["in_service"] & pp_net.gen["controllable"].astype(bool)).values
    room_up = np.where(is_movable, (max_generation - initial_generation).clip(lower=0).fillna(0), 0)
    room_down = np.where(is_movable, (initial_generation - min_generation).clip(lower=0).fillna(0), 0)
    return room_up, room_down


def pair_generators(sensitivity, room_up, room_down, excess_flow, milestones):
    """Greedy pairing. Returns (relief MW, total redispatch MW, effect of the last pair) at each milestone."""
    generators_to_lower, generators_to_raise = np.argsort(-sensitivity), np.argsort(sensitivity)
    remaining_down, remaining_up = room_down.copy(), room_up.copy()
    pending_milestones = sorted(milestone for milestone in milestones if milestone < excess_flow) + [excess_flow]
    lower_rank = raise_rank = 0
    relief = total_redispatch = 0.0
    table_rows = []
    while pending_milestones and lower_rank < len(sensitivity) and raise_rank < len(sensitivity):
        lowered, raised = generators_to_lower[lower_rank], generators_to_raise[raise_rank]
        if remaining_down[lowered] <= 1e-9:
            lower_rank += 1
            continue
        if remaining_up[raised] <= 1e-9:
            raise_rank += 1
            continue
        pair_effect = sensitivity[lowered] - sensitivity[raised]
        if pair_effect <= 0:
            break
        shifted_power = min(remaining_down[lowered], remaining_up[raised],
                            (pending_milestones[0] - relief) / pair_effect)
        relief += shifted_power * pair_effect
        total_redispatch += 2 * shifted_power
        remaining_down[lowered] -= shifted_power
        remaining_up[raised] -= shifted_power
        if relief >= pending_milestones[0] - 1e-6:
            table_rows.append((relief, total_redispatch, pair_effect))
            pending_milestones.pop(0)
    return table_rows


def analyse_branch(pp_net, branch_name, room_up, room_down):
    """Prints the redispatch table of one overloaded branch and returns the sensitivity of every generator."""
    flow, limit, sensitivity = branch_sensitivities(pp_net, branch_name)
    flow_direction = np.sign(flow)
    sensitivity = sensitivity * flow_direction  # positive: injecting there increases the loading
    excess_flow = abs(flow) - limit
    print(f"\n{branch_name}: "
          f"{abs(flow):.1f} MW, limit {limit:.1f} MW, excess {excess_flow:.1f} MW")

    print("\nOverload removed | Total redispatch | Effect of last pair per 100 MW shifted")
    table_rows = pair_generators(sensitivity, room_up, room_down, excess_flow, milestones=[5, 10, 20, 30, 40, 50, 60])
    for relief, total_redispatch, pair_effect in table_rows:
        print(f"{relief:13.1f} MW | {total_redispatch / 1000:13.1f} GW | {100 * pair_effect:.2f} MW")
    if not table_rows or table_rows[-1][0] < excess_flow - 1e-6:
        print("The overload cannot be removed by generator redispatch alone")

    generator_table = pd.DataFrame({
        "monitored_branch": branch_name,
        "name": pp_net.gen["name"].values,
        "type": pp_net.gen["type"].values,
        "sensitivity": sensitivity,
        "room_up_mw": room_up,
        "room_down_mw": room_down,
    }).sort_values("sensitivity", ascending=False)
    columns = ["name", "type", "sensitivity"]
    print("\nBest generators to LOWER")
    print(generator_table[generator_table["room_down_mw"] > 20].head(10)[columns + ["room_down_mw"]].to_string(index=False))
    print("\nBest generators to RAISE")
    print(generator_table[generator_table["room_up_mw"] > 20].tail(10).iloc[::-1][columns + ["room_up_mw"]].to_string(index=False))
    return generator_table


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--network_file", default="temp copy.xiidm")
    parser.add_argument("--outage", required=True, help="Line or transformer to disconnect")
    parser.add_argument("--par", default=os.getenv("PAR_FILE"), help="Dynawo .par file holding governor_KGover")
    parser.add_argument("--time", type=float, default=1200, help="Available time in seconds, for the ramp limits")
    parser.add_argument("--csv", default="generator_sensitivities.csv", help="Output file for all sensitivities")
    arguments = parser.parse_args()

    network = ps.network.load(arguments.network_file)
    if arguments.par is None:
        parser.error("give --par or set the PAR_FILE environment variable")
    governor_kgover = read_governor_kgover(network.get_generators().index, arguments.par)
    pp_net = contingency_finder.ContingencyFinder(network, n_jobs=1, mode="opf",
                                                  governor_kgover=governor_kgover).pp_net
    contingency_finder.change_contingency_state_pp(pp_net, arguments.outage, False)

    initial_generation = fcr(pp_net)
    pp_net.gen["p_mw"] = initial_generation
    pp.rundcpp(pp_net)
    monitored_branches = overloaded_branch_names(pp_net)
    if not monitored_branches:
        print(f"\nNo overload after losing {arguments.outage}")
        return
    print(f"\nOverloaded after losing {arguments.outage}: {', '.join(monitored_branches)}")

    room_up, room_down = redispatch_bounds(pp_net, initial_generation, arguments.time)
    generator_tables = [analyse_branch(pp_net, branch_name, room_up, room_down) for branch_name in monitored_branches]
    all_sensitivities = pd.concat(generator_tables)
    all_sensitivities.to_csv(arguments.csv, index=False)
    print(f"\nSensitivities of {len(pp_net.gen)} generators for each overloaded branch written to {arguments.csv}")


if __name__ == "__main__":
    main()
