"""
Copyright (c) 2026, RTE (https://www.rte-france.com)
See AUTHORS.md
SPDX-License-Identifier: MPL-2.0
This file is part of Twin-CR, a platform for real-time cyber-physical
co-simulation of power systems.
"""

import andes
import numpy as np
import pandas as pd
import pypowsybl as ps

from matplotlib import pyplot as plt

from fast_cpf import install_fast_cpf
from generation_dispatch import MAX_LOAD_INCREASE_FRACTION, distribute_load_increase, read_generators
from pypowsybl_to_andes import pypowsybl_to_andes


# ANDES default is 500, which the continuation exceeds before reaching the nose when generators have limited headroom
MAX_CPF_STEPS = 3000


def dispatch_targets(system, generators, load_ids, load_increase_fraction, increased_load_ids=None,
                     increased_generator_ids=None):
    """
    Loading targets of the CPF (arguments ``p0_target``, ``q0_target`` and ``pg_target`` of ``CPF.run``): lambda = 1 is
    an increase of ``load_increase_fraction`` of the loads (P and Q), the generation following it as defined in
    generation_dispatch.py. The loads are the PQ devices named in ``load_ids``; the other PQ devices (batteries,
    generators that do not regulate the voltage) keep their power, except the generators that take part in the
    increase. Their power is computed from the current ANDES state, so a case already applied (disconnected devices,
    changed setpoints) is taken into account. The generators of the slack bus are in the Slack, which keeps their share
    and the losses.

    ``generators``: pypowsybl generators table from ``read_generators``.
    ``increased_load_ids``: the loads that increase (default: all the ``load_ids``). The others keep their power; the
    generation follows the increase of these loads alone.
    ``increased_generator_ids``: if given, no load increases: these (wind / solar) generators increase by
    ``load_increase_fraction`` (capped at max_p) and the controllable generators decrease to compensate.
    """
    mva = system.config.mva
    pq_names = np.asarray(system.PQ.name.v)
    is_load = np.isin(pq_names, list(load_ids)) & (np.asarray(system.PQ.ue.v) > 0)
    total_load_mw = system.PQ.p0.v[is_load].sum() * mva
    if increased_load_ids is not None:
        is_load = is_load & np.isin(pq_names, list(increased_load_ids))
    if increased_generator_ids is not None:
        is_load = np.zeros_like(is_load)
    increased_load_mw = system.PQ.p0.v[is_load].sum() * mva

    p0_target = system.PQ.p0.v.copy()
    q0_target = system.PQ.q0.v.copy()
    p0_target[is_load] *= 1 + load_increase_fraction
    q0_target[is_load] *= 1 + load_increase_fraction

    current_generators = generators.copy()
    for model, active_power_pu in ((system.PV, system.PV.p.v), (system.PQ, -system.PQ.p0.v)):
        names = pd.Index(model.name.v)
        known = names.isin(current_generators.index)
        current_generators.loc[names[known], "target_p"] = active_power_pu[known] * mva
        current_generators.loc[names[known], "connected"] = np.asarray(model.ue.v)[known] > 0

    group_change_mw = pd.Series(0.0, index=current_generators.index)
    if increased_generator_ids is not None:
        group_ids = [generator_id for generator_id in increased_generator_ids if generator_id in current_generators.index]
        group = current_generators.loc[group_ids]
        group = group[group["connected"]]
        increased_p_mw = np.minimum(group["target_p"] * (1 + load_increase_fraction), group["max_p"])
        group_change_mw[group.index] = increased_p_mw - group["target_p"]
        increased_load_mw = -group_change_mw.sum() / load_increase_fraction  # generation up is load down

    change_mw, unallocated_mw = distribute_load_increase(
        current_generators, load_increase_fraction * increased_load_mw, total_load_mw)
    change_mw = change_mw + group_change_mw
    if unallocated_mw > 1.0:  # MW, above rounding errors
        print(f"Generators cannot cover {unallocated_mw:.0f} MW of the load increase: the slack takes it")

    pv_change_pu = change_mw.reindex(system.PV.name.v).fillna(0.0).to_numpy() / mva
    p0_target -= change_mw.reindex(pq_names).fillna(0.0).to_numpy() / mva  # negative load
    return p0_target, q0_target, system.PV.p.v + pv_change_pu


def run_dispatch_cpf(system, generators, load_ids, load_increase_fraction=MAX_LOAD_INCREASE_FRACTION,
                     increased_load_ids=None, increased_generator_ids=None, targets=None):
    """CPF of ``system`` (power flow already solved) towards a load increase of ``load_increase_fraction`` followed by
    the generation (see ``dispatch_targets``): ``max_lam * load_increase_fraction`` is the largest load increase (of the
    ``increased_load_ids`` only, when given). ``targets``: the result of ``dispatch_targets`` if already computed."""
    if targets is None:
        targets = dispatch_targets(
            system, generators, load_ids, load_increase_fraction, increased_load_ids, increased_generator_ids)
    p0_target, q0_target, pg_target = targets
    system.CPF.config.max_steps = MAX_CPF_STEPS
    
    converged = system.CPF.run(p0_target=p0_target, q0_target=q0_target, pg_target=pg_target)

    lam = system.CPF.lam
    nose = np.argmax(lam)

    # Weakest bus = largest voltage drop from base to nose.
    weak = np.argmax(system.CPF.V[:, 0] - system.CPF.V[:, nose])
    return converged, system.Bus.name.v[weak]


def continuation_powerflow(net, plot=False):
    andes.config_logger(stream_level=20)

    # ss = andes.load(andes.get_case('ieee14/ieee14.json'))
    ss = pypowsybl_to_andes(net)
    ss.PFlow.run()

    install_fast_cpf(ss)  # factorize only the sparse Jacobian instead of the bordered one (~9x faster)
    converged, weak_bus = run_dispatch_cpf(ss, read_generators(net), net.get_loads().index)

    if plot:
        lam = ss.CPF.lam
        nose = np.argmax(lam)

        # Weakest bus = largest voltage drop from base to nose.
        weak = np.argmax(ss.CPF.V[:, 0] - ss.CPF.V[:, nose])
        
        fig, ax = plt.subplots()
        ax.plot(lam, ss.CPF.V[weak, :], 'k-', linewidth=1.2)
        ax.plot(lam[nose], ss.CPF.V[weak, nose], 'r*', markersize=10)
        ax.set_xlabel(r'$\lambda$')
        ax.set_ylabel(f'|V| at Bus {ss.Bus.idx.v[weak]} (pu)')
        ax.grid(True, alpha=0.3)
        fig.tight_layout()
        plt.show()

    return ss.CPF.max_lam * MAX_LOAD_INCREASE_FRACTION, weak_bus


if __name__ == "__main__":
    net = ps.network.load("temp copy.xiidm")
    max_lam, weak_bus = continuation_powerflow(net, False)
    print(max_lam, weak_bus)
