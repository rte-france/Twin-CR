"""
Copyright (c) 2026, RTE (https://www.rte-france.com)
See AUTHORS.md
SPDX-License-Identifier: MPL-2.0
This file is part of Twin-CR, a platform for real-time cyber-physical
co-simulation of power systems.

Display a set of loads as dots on the map: the position of a load is the one of its substation, the size of its dot the
active power. The other loads are drawn in grey for reference. The set is either
- ``--branch``: the loads electrically close to a branch, which the CPF contingency finder increases for that
  contingency (the branch is in service: the loads that its outage would island are included), the substations of the
  branch being marked, or
- ``--group``: a load group (substation cluster of the finder). Without any of them, the groups are listed.

Usage: python plot_load_group.py network.xiidm (--branch ".ALGR 7 .LIXH 1" | --group 3) [--output zone.png]
Needs COORDINATES_FILE (see clusters.py), from the environment or a .env file.
"""

import argparse
import sys
from pathlib import Path

import pandas as pd
import pypowsybl as ps
from dotenv import load_dotenv
from matplotlib import pyplot as plt

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from clusters import get_clusters, load_coordinates
from cpf_contingency_finder import CpfRunner, group_elements_by_cluster

CLUSTER_COUNT = 25  # as in CpfContingencyFinder
MINIMUM_DOT_SIZE = 8
MAXIMUM_DOT_SIZE = 200


def add_positions(network, load_ids, report_missing=True):
    """Loads with their substation, active power and map position (substations without coordinates are dropped)."""
    loads = network.get_loads(attributes=["p0", "voltage_level_id"]).loc[load_ids]
    loads = loads.join(network.get_voltage_levels()[["substation_id"]], on="voltage_level_id")
    coordinates = pd.DataFrame(load_coordinates(), columns=["substation_id", "x", "y"]).drop_duplicates("substation_id")
    loads = loads.merge(coordinates, how="left", on="substation_id")
    missing_count = loads["x"].isna().sum()
    if missing_count and report_missing:
        print(f"{missing_count} loads are in substations without coordinates: not displayed")
    return loads.dropna(subset=["x", "y"])


def get_group_loads(network, group):
    load_groups = group_elements_by_cluster(network, "load", get_clusters(CLUSTER_COUNT))
    if group not in load_groups:
        raise SystemExit(f"Unknown group {group!r}. Available groups: {sorted(load_groups)}")
    return add_positions(network, load_groups[group])


def get_branch_substation_ids(network, branch_id):
    voltage_levels = network.get_voltage_levels()["substation_id"]
    for branches in (network.get_lines(), network.get_2_windings_transformers()):
        if branch_id in branches.index:
            branch = branches.loc[branch_id]
            return sorted({voltage_levels[branch["voltage_level1_id"]], voltage_levels[branch["voltage_level2_id"]]})
    raise SystemExit(f"Unknown branch {branch_id!r}")


def get_loads_near_branch(network, branch_id):
    """Loads selected by the finder for the branch (electrical distance), and the substations of the branch."""
    substation_ids = get_branch_substation_ids(network, branch_id)
    near_load_ids = CpfRunner(network)._loads_near_branches([branch_id])
    if near_load_ids is None:
        raise SystemExit(f"No load can be selected near {branch_id!r}: its ends are slack buses")
    return add_positions(network, near_load_ids), substation_ids


def plot_loads(network, loads, label, output_file, highlighted_substation_ids=()):
    substation_positions = pd.DataFrame(load_coordinates(), columns=["substation_id", "x", "y"])
    figure, axes = plt.subplots(figsize=(8, 8))
    all_loads = add_positions(network, network.get_loads().index, report_missing=False)
    axes.scatter(all_loads["x"], all_loads["y"], s=3, color="lightgrey", label="other loads")

    # One dot per substation, sized by the total load there
    load_by_substation = loads.groupby(["substation_id", "x", "y"], as_index=False)["p0"].sum()
    relative_power = load_by_substation["p0"] / load_by_substation["p0"].max()
    dot_sizes = MINIMUM_DOT_SIZE + (MAXIMUM_DOT_SIZE - MINIMUM_DOT_SIZE) * relative_power
    axes.scatter(load_by_substation["x"], load_by_substation["y"], s=dot_sizes, color="tab:red", alpha=0.7,
                 label=f"{label}: {len(loads)} loads, {loads['p0'].sum():.0f} MW")

    highlighted = substation_positions[substation_positions["substation_id"].isin(highlighted_substation_ids)]
    if not highlighted.empty:
        axes.scatter(highlighted["x"], highlighted["y"], s=80, marker="*", color="black", label="branch substations")

    axes.set_aspect(1 / 0.67)  # longitude degrees are shorter than latitude degrees at French latitudes
    axes.set_xlabel("longitude")
    axes.set_ylabel("latitude")
    axes.legend(loc="lower left")
    figure.tight_layout()
    if output_file:
        figure.savefig(output_file, dpi=150)
    else:
        plt.show()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--network_file", help="IIDM network file", default="temp copy.xiidm")
    parser.add_argument("--branch", help="id of a line or transformer: show the loads near it", default="EGUZOL71MARMA")#PLAUDY741")
    parser.add_argument("--group", help="load group (cluster number, or country code for substations without cluster)")
    parser.add_argument("--output", help="image file to write instead of opening a window")
    arguments = parser.parse_args()

    load_dotenv()
    network = ps.network.load(arguments.network_file)
    if arguments.branch is not None:
        loads, branch_substation_ids = get_loads_near_branch(network, arguments.branch)
        plot_loads(network, loads, f"near {arguments.branch}", arguments.output, branch_substation_ids)
        return
    if arguments.group is None:
        groups = group_elements_by_cluster(network, "load", get_clusters(CLUSTER_COUNT))
        for group, load_ids in sorted(groups.items()):
            print(f"{group}: {len(load_ids)} loads")
        return
    plot_loads(network, get_group_loads(network, arguments.group), f"group {arguments.group}", arguments.output)


if __name__ == "__main__":
    main()
