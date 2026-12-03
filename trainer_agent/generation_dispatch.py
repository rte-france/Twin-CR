"""
Copyright (c) 2026, RTE (https://www.rte-france.com)
See AUTHORS.md
SPDX-License-Identifier: MPL-2.0
This file is part of Twin-CR, a platform for real-time cyber-physical
co-simulation of power systems.

How the generation follows a load increase, shared by the continuation power flow (continuation_powerflow.py) and the
script sending the load increase to Dynawo (scripts/increase_all_loads.py), so that both simulate the same scenario.

Rule: every controllable generator moves in proportion to its headroom (``max_p - p`` for an increase, ``p - min_p``
for a decrease), so all of them reach their limit at the same time, at the maximum load increase
(``MAX_LOAD_INCREASE_FRACTION`` of the load). Wind and solar are not controllable and keep their production.

The network has aggregated generators with a placeholder ``max_p`` (30 000 MW) that stand for the production capacity
abroad. They would otherwise take most of the increase, so their headroom is capped: the maximum load increase minus
the headroom of the real generators, shared equally between them (never negative).
"""

import pandas as pd

MAX_LOAD_INCREASE_FRACTION = 0.5
AGGREGATED_GENERATOR_MIN_MAX_P_MW = 3000.  # the largest real generator has a max_p of about 1800 MW
UNCONTROLLABLE_ENERGY_SOURCES = ("WIND", "SOLAR")
MINIMUM_PRODUCING_P_MW = 1e-3  # a unit at zero is offline. A unit on standby (e.g. pumped storage) can be started

GENERATOR_ATTRIBUTES = ["connected", "target_p", "min_p", "max_p", "energy_source", "bus_id"]


def read_generators(network) -> pd.DataFrame:
    """Generators table of ``distribute_load_increase``: the pypowsybl generators with the columns
    ``GENERATOR_ATTRIBUTES`` and ``in_main_component``, whether their bus is energised (main synchronous component).
    A generator on a bus cut from the network, even if ``connected``, cannot follow the load."""
    generators = network.get_generators(attributes=GENERATOR_ATTRIBUTES)
    synchronous_component = network.get_buses(attributes=["synchronous_component"])["synchronous_component"]
    generators["in_main_component"] = generators["bus_id"].map(synchronous_component) == 0
    return generators


def distribute_load_increase(generators: pd.DataFrame, load_increase_mw: float, total_load_mw: float):
    """
    Share a load increase (MW, negative for a decrease) between the generators.

    ``generators``: table from ``read_generators`` (``target_p`` is the current active power, generator
    convention). ``total_load_mw`` is the current load, which defines the maximum load
    increase used to cap the aggregated generators.

    Returns (``change_mw``, ``unallocated_mw``): the change of active power of each generator (same index, zero for
    those that do not take part: disconnected or on a de-energised bus, stopped or offline, wind, solar), and the part of the load increase that the
    generators cannot take (to be absorbed by the slack).
    """
    direction = 1.0 if load_increase_mw >= 0 else -1.0
    is_started = generators["target_p"] >= generators["min_p"]  # a stopped unit does not start to follow the load
    takes_part = (generators["connected"] & generators["in_main_component"] & is_started & (generators["target_p"] > MINIMUM_PRODUCING_P_MW)
                  & ~generators["energy_source"].isin(UNCONTROLLABLE_ENERGY_SOURCES))
    limit_p = generators["max_p"] if direction > 0 else generators["min_p"]
    headroom = (direction * (limit_p - generators["target_p"])).clip(lower=0).where(takes_part, 0.0)

    is_aggregated = takes_part & (generators["max_p"] >= AGGREGATED_GENERATOR_MIN_MAX_P_MW)
    if is_aggregated.any():
        maximum_load_increase_mw = MAX_LOAD_INCREASE_FRACTION * total_load_mw
        real_headroom_mw = headroom[~is_aggregated].sum()
        aggregated_headroom_cap_mw = max(maximum_load_increase_mw - real_headroom_mw, 0.0) / is_aggregated.sum()
        headroom[is_aggregated] = headroom[is_aggregated].clip(upper=aggregated_headroom_cap_mw)

    total_headroom_mw = headroom.sum()
    amount_mw = abs(load_increase_mw)
    if total_headroom_mw <= 0:
        return headroom * 0.0, amount_mw
    change_mw = direction * headroom * min(1.0, amount_mw / total_headroom_mw)
    return change_mw, max(amount_mw - total_headroom_mw, 0.0)
