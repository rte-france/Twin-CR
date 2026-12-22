"""
Copyright (c) 2025-2026, RTE (https://www.rte-france.com)
See AUTHORS.md
SPDX-License-Identifier: MPL-2.0
This file is part of Twin-CR, a platform for real-time cyber-physical
co-simulation of power systems.
"""

import argparse
import os
import sys
from pathlib import Path

import pypowsybl as ps
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from generation_dispatch import distribute_load_increase, read_generators

MINIMUM_CHANGE_MW = 1e-3


def load_network(iidm_file, iidm_url):
    """Network from a local file, or fetched from the Game Master if there is no file."""
    if iidm_file is not None:
        return ps.network.load(iidm_file)
    response = requests.get(iidm_url)
    response.raise_for_status()
    return ps.network.load_from_string("network.iidm", response.text)


def get_connected_loads(network):
    loads = network.get_loads(attributes=["connected", "p0"])
    return loads[loads["connected"]]


def get_generator_setpoints(generators, load_increase_mw, total_load_mw):
    """New active power (MW) of each generator taking part in a load change (MW, negative for a decrease), the generators
    following the loads as in the continuation power flow (see generation_dispatch.py). ``generators``: from ``read_generators``."""
    change_mw, unallocated_mw = distribute_load_increase(generators, load_increase_mw, total_load_mw)
    if unallocated_mw > 1.0:  # MW, above rounding errors
        print(f"WARNING: the generators cannot cover {unallocated_mw:.0f} MW of the load change")
    changed = change_mw.abs() > MINIMUM_CHANGE_MW
    return (generators.loc[changed, "target_p"] + change_mw[changed]).to_dict()


def compute_nose_percent(network):
    """Load increase (%) of all the loads that brings the network to its nose (voltage collapse), from a continuation
    power flow (continuation_powerflow.py)."""
    from continuation_powerflow import continuation_powerflow  # heavy import (ANDES), only needed by --cpf
    nose_increase_fraction, weak_bus = continuation_powerflow(network)
    print(f"Nose of the CPF: loads increased by {nose_increase_fraction * 100:.2f}%, weak bus: {weak_bus}")
    return nose_increase_fraction * 100


def get_load_names_and_generator_setpoints(network, percent):
    """Names of the connected loads, and the new active power (MW) of each generator taking part in the load change."""
    loads = get_connected_loads(network)
    total_load_mw = loads["p0"].sum()
    return list(loads.index), get_generator_setpoints(read_generators(network), percent / 100 * total_load_mw, total_load_mw)


def build_dsl_command(load_names, generator_setpoints_mw, percent, duration_seconds, percent_by_load=None):
    """One DSL line per load (percentage change, a negative percent decreases) and per generator (absolute setpoint,
    which also works for a unit starting from standby). ``percent_by_load``: the loads whose percentage differs from ``percent``."""
    ramp = f"after [0 seconds, {duration_seconds} seconds ] with law linear, " if duration_seconds > 0 else ""
    percent_by_load = percent_by_load or {}
    load_lines = ""
    for load in load_names:
        load_percent = percent_by_load.get(load, percent)
        action = "increase" if load_percent >= 0 else "decrease"
        # P and Q are separate inputs: the CPF scales both (constant power factor), so Q must follow P
        for channel in ("P", "Q"):
            load_lines += f"{ramp}{action} load \"{load}\" input \"{channel}\" by {round(abs(load_percent), 4)}%;\n"
    generator_lines = "".join(f"{ramp}set generator \"{generator}\" input \"P\" to {setpoint_mw:.4f};\n"
                              for generator, setpoint_mw in generator_setpoints_mw.items())
    return load_lines + generator_lines


def send_dsl_command(game_master_url, dsl_command):
    return requests.post(f"{game_master_url}/trainer/dsl_command",
                         json={"dsl_command": dsl_command, "source": "Trainer Agent"})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Send a DSL command increasing (or decreasing if negative) all loads by a percentage, the generators following them (shared by headroom, see generation_dispatch.py).")
    parser.add_argument("--percent", default=24, type=float, help="Percentage of change applied to every load, e.g. 10 or -5")
    parser.add_argument("--duration", type=int, default=60, help="Seconds of the linear ramp (0 for an instant change)")
    parser.add_argument("--iidm-file", default=None, help="Local iidm file listing the loads (default: fetched from the Game Master)")
    parser.add_argument("--iidm-url", default="http://localhost:8083/iidm")
    parser.add_argument("--game-master-url", default=f"http://localhost:{os.getenv('DSL_SERVER_PORT', '8000')}")
    parser.add_argument("--cpf", action="store_true",
                        help="ignore --percent: compute the nose with a continuation power flow and increase the loads by "
                             "--lambda-fraction of it (the network is fetched from the Game Master unless --iidm-file is given)")
    parser.add_argument("--lambda-fraction", type=float, default=1.0,
                        help="with --cpf, fraction of the nose load increase to apply (the nose itself has no power flow solution, use < 1)")
    parser.add_argument("--no-generators", action="store_true", help="Only change the loads, the generators keep their active power (the governors react)")
    parser.add_argument("--dry-run", action="store_true", help="Print the DSL command without sending it")
    arguments = parser.parse_args()

    network = load_network(arguments.iidm_file, arguments.iidm_url)
    percent = arguments.percent
    if arguments.cpf:
        percent = compute_nose_percent(network) * arguments.lambda_fraction
        print(f"Loads increased by {percent:.2f}% ({arguments.lambda_fraction} x nose)")
    load_names, generator_setpoints_mw = get_load_names_and_generator_setpoints(network, percent)
    if arguments.no_generators:
        generator_setpoints_mw = {}
    dsl_command = build_dsl_command(load_names, generator_setpoints_mw, percent, arguments.duration)
    print(dsl_command)
    print(f"{len(load_names)} loads, {len(generator_setpoints_mw)} generators set")

    if not arguments.dry_run:
        response = send_dsl_command(arguments.game_master_url, dsl_command)
        print(response.status_code, response.text)

    if arguments.cpf:
        print(f"Loads increased by {percent:.2f}% ({arguments.lambda_fraction} x nose)")