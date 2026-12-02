"""
Copyright (c) 2025-2026, RTE (https://www.rte-france.com)
See AUTHORS.md
SPDX-License-Identifier: MPL-2.0
This file is part of Twin-CR, a platform for real-time cyber-physical
co-simulation of power systems.
"""

import argparse
import os

import pypowsybl as ps
import requests


def get_load_names(iidm_file, iidm_url):
    """Names of the connected loads of the pypowsybl network, read from a file or fetched from the Game Master."""
    if iidm_file is not None:
        network = ps.network.load(iidm_file)
    else:
        response = requests.get(iidm_url)
        response.raise_for_status()
        network = ps.network.load_from_string("loads.iidm", response.text)
    loads = network.get_loads()
    return list(loads.index[loads["connected"]])


def build_dsl_command(load_names, percent, duration_seconds):
    """One DSL line per load; a negative percent decreases the loads."""
    amount = abs(percent)
    action = "increase" if percent >= 0 else "decrease"
    ramp = f"after [0 seconds, {duration_seconds} seconds ] with law linear, " if duration_seconds > 0 else ""
    return "".join(f"{ramp}{action} load \"{load}\" input \"P\" by {amount}%;\n" for load in load_names)


def send_dsl_command(game_master_url, dsl_command):
    return requests.post(f"{game_master_url}/trainer/dsl_command",
                         json={"dsl_command": dsl_command, "source": "Trainer Agent"})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Send a DSL command increasing (or decreasing if negative) all loads by a percentage.")
    parser.add_argument("--percent", default=30, type=float, help="Percentage of change applied to every load, e.g. 10 or -5")
    parser.add_argument("--duration", type=int, default=120, help="Seconds of the linear ramp (0 for an instant change)")
    parser.add_argument("--iidm-file", default=None, help="Local iidm file listing the loads (default: fetched from the Game Master)")
    parser.add_argument("--iidm-url", default="http://localhost:8083/iidm")
    parser.add_argument("--game-master-url", default=f"http://localhost:{os.getenv('DSL_SERVER_PORT', '8000')}")
    parser.add_argument("--dry-run", action="store_true", help="Print the DSL command without sending it")
    arguments = parser.parse_args()

    load_names = get_load_names(arguments.iidm_file, arguments.iidm_url)
    dsl_command = build_dsl_command(load_names, arguments.percent, arguments.duration)
    print(dsl_command)
    print(f"{len(load_names)} loads")

    if not arguments.dry_run:
        response = send_dsl_command(arguments.game_master_url, dsl_command)
        print(response.status_code, response.text)
