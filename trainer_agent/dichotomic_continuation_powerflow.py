"""
Copyright (c) 2026, RTE (https://www.rte-france.com)
See AUTHORS.md
SPDX-License-Identifier: MPL-2.0
This file is part of Twin-CR, a platform for real-time cyber-physical
co-simulation of power systems.

Naive alternative to the ANDES continuation power flow (continuation_powerflow.py), using only the pypowsybl load flow:
a dichotomic search of the largest load increase for which the AC load flow still converges.

The scenario is the same as in the ANDES implementation: every connected load increases by the same fraction (P and Q,
constant power factor) and the generation follows as defined in generation_dispatch.py. The result is a lower bound of
the nose of the PV curve, within ``tolerance_fraction``. Unlike the CPF, it has no information on the curve itself, and a
load flow that diverges before the nose (a poor initial point) shortens the result.
"""

import numpy as np
import pypowsybl as ps

from generation_dispatch import MAX_LOAD_INCREASE_FRACTION, distribute_load_increase, read_generators

TRIAL_VARIANT_ID = "dichotomic_cpf_trial"
DEFAULT_TOLERANCE_FRACTION = 5e-4  # 0.05 % of load increase


def default_loadflow_parameters():
    """Parameters of the load flow, starting each trial from the solved base case (continuation-like initial point)."""
    return ps.loadflow.Parameters(
        transformer_voltage_control_on=True,
        distributed_slack=True,
        voltage_init_mode=ps.loadflow.VoltageInitMode.DC_VALUES)


def apply_load_increase(network, base_loads, base_generators, load_increase_fraction):
    """Increase the connected loads of the working variant of ``network`` by ``load_increase_fraction`` of their base
    value, and move the generators as ``distribute_load_increase`` shares the increase. ``base_loads``: connected loads
    (columns p0, q0) and ``base_generators``: table from ``read_generators``, both of the base case."""
    total_load_mw = base_loads["p0"].sum()
    change_mw, unallocated_mw = distribute_load_increase(
        base_generators, load_increase_fraction * total_load_mw, total_load_mw)
    # unallocated power is taken by the distributed slack of the load flow, as by the slack bus of the CPF

    network.update_loads(
        id=base_loads.index,
        p0=base_loads["p0"] * (1 + load_increase_fraction),
        q0=base_loads["q0"] * (1 + load_increase_fraction))
    moved = change_mw[change_mw != 0.0]
    network.update_generators(id=moved.index, target_p=base_generators.loc[moved.index, "target_p"] + moved)


def converges_at(network, base_variant_id, base_loads, base_generators, load_increase_fraction, parameters):
    """Whether the load flow converges with the loads increased by ``load_increase_fraction``, and the bus voltages (pu)
    of that load flow (``None`` if it did not converge). The base case is left untouched: the trial runs on a variant."""
    network.clone_variant(base_variant_id, TRIAL_VARIANT_ID, may_overwrite=True)
    network.set_working_variant(TRIAL_VARIANT_ID)
    try:
        apply_load_increase(network, base_loads, base_generators, load_increase_fraction)
        results = ps.loadflow.run_ac(network, parameters)
        converged = results[0].status == ps.loadflow.ComponentStatus.CONVERGED
        if not converged:
            return False, None
        buses = network.get_buses(attributes=["v_mag", "v_angle"])
        nominal_voltages_kv = network.get_voltage_levels()["nominal_v"]
        bus_voltage_level = network.get_buses()["voltage_level_id"]
        return True, buses["v_mag"] / bus_voltage_level.map(nominal_voltages_kv)
    finally:
        network.set_working_variant(base_variant_id)
        network.remove_variant(TRIAL_VARIANT_ID)


def dichotomic_continuation_powerflow(network, parameters=None, tolerance_fraction=DEFAULT_TOLERANCE_FRACTION,
                                      upper_bound_fraction=MAX_LOAD_INCREASE_FRACTION):
    """
    Largest load increase (fraction of the load, 0.1 = +10 %) with a converging load flow, found by bisection on
    [0, ``upper_bound_fraction``] to within ``tolerance_fraction``. The loads and generators of ``network`` are not
    modified (the base case must already be solved).

    Returns (``max_increase_fraction``, ``weak_bus``, ``upper_bound_reached``): the weakest bus is the one with the
    largest voltage drop between the base case and the last converging load flow. If the load flow still converges at
    ``upper_bound_fraction``, that bound is returned with ``upper_bound_reached`` True (the nose is beyond it).
    """
    parameters = parameters if parameters is not None else default_loadflow_parameters()
    base_variant_id = network.get_working_variant_id()

    loads = network.get_loads(attributes=["connected", "p0", "q0"])
    base_loads = loads[loads["connected"]][["p0", "q0"]]
    base_generators = read_generators(network)

    base_buses = network.get_buses(attributes=["v_mag"])
    nominal_voltages_kv = network.get_voltage_levels()["nominal_v"]
    bus_voltage_level = network.get_buses()["voltage_level_id"]
    base_voltages_pu = base_buses["v_mag"] / bus_voltage_level.map(nominal_voltages_kv)

    def trial(load_increase_fraction):
        return converges_at(network, base_variant_id, base_loads, base_generators, load_increase_fraction, parameters)

    converged, voltages_pu = trial(upper_bound_fraction)
    if converged:
        voltage_drop = (base_voltages_pu - voltages_pu).fillna(0.0)
        return upper_bound_fraction, voltage_drop.idxmax(), True

    converging_fraction, diverging_fraction = 0.0, upper_bound_fraction
    last_converged_voltages_pu = base_voltages_pu
    while diverging_fraction - converging_fraction > tolerance_fraction:
        middle_fraction = (converging_fraction + diverging_fraction) / 2
        converged, voltages_pu = trial(middle_fraction)
        if converged:
            converging_fraction, last_converged_voltages_pu = middle_fraction, voltages_pu
        else:
            diverging_fraction = middle_fraction

    voltage_drop = (base_voltages_pu - last_converged_voltages_pu).fillna(0.0)
    return converging_fraction, voltage_drop.idxmax(), False


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="Dichotomic search of the load increase (%) above which the pypowsybl load flow diverges")
    parser.add_argument("--network_path", default="../examples/dynawaltz_20260404_1150/dynawaltz_20260404_1150.iidm",
                        help="iidm / xiidm file")
    parser.add_argument("--tolerance", type=float, default=DEFAULT_TOLERANCE_FRACTION * 100,
                        help="precision of the search, in %% of load increase")
    parser.add_argument("--upper-bound", type=float, default=MAX_LOAD_INCREASE_FRACTION * 100,
                        help="largest load increase tried, in %%")
    arguments = parser.parse_args()

    network = ps.network.load(arguments.network_path)
    
    base_results = ps.loadflow.run_ac(network, default_loadflow_parameters())
    if base_results[0].status != ps.loadflow.ComponentStatus.CONVERGED:
        raise SystemExit("The base case does not converge")

    max_increase_fraction, weak_bus, upper_bound_reached = dichotomic_continuation_powerflow(
        network, tolerance_fraction=arguments.tolerance / 100, upper_bound_fraction=arguments.upper_bound / 100)
    if upper_bound_reached:
        print(f"WARNING: the load flow still converges at the upper bound: the nose is beyond {max_increase_fraction * 100:.2f}%")
    print(f"Largest load increase with a converging load flow: {max_increase_fraction * 100:.2f}%, weak bus: {weak_bus}")
