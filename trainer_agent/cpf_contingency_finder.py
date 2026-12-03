"""
Copyright (c) 2026, RTE (https://www.rte-france.com)
See AUTHORS.md
SPDX-License-Identifier: MPL-2.0
This file is part of Twin-CR, a platform for real-time cyber-physical
co-simulation of power systems.

Continuation power flow (ANDES) on every N-1 branch contingency and on the load / generator group increases.
For each case the maximum loading factor ``max_lambda`` is returned (lambda = 1 means a load increase of
``MAX_LOAD_INCREASE_FRACTION``, followed by the generation as in generation_dispatch.py): the smaller it is, the closer the case is to voltage collapse.
The group cases follow the same rule before the CPF: the generation compensates the group's load (or wind / solar)
change in proportion to its headroom, instead of leaving it to the slack.

The pypowsybl network is converted to ANDES once per worker. A contingency is applied by opening the branch in ANDES
(and the shunts that the conversion created for it), a group increase by changing the setpoints of its elements; the
base case is restored after each case.
"""

import multiprocessing as mp
import os

import andes
import numpy as np
import scipy.sparse as sparse
from scipy.sparse.csgraph import connected_components
import pandas as pd
import pypowsybl as ps

from tqdm import tqdm

from clusters import get_clusters
from continuation_powerflow import run_dispatch_cpf
from fast_cpf import install_fast_cpf
from generation_dispatch import MAX_LOAD_INCREASE_FRACTION, distribute_load_increase, read_generators
from pypowsybl_to_andes import pypowsybl_to_andes

INCREASE_LOAD_PERCENT = 30

BRANCH_KIND = "branch"
LOAD_GROUP_KIND = "load_group"
GENERATOR_GROUP_KIND = "generator_group"


def group_elements_by_cluster(network, element_type, substation_clusters):
    """
    Pypowsybl ids of the connected loads (``element_type="load"``) or wind / solar generators
    (``element_type="generator"``), by group: the substation cluster, or the country for substations without cluster.
    """
    if element_type == "generator":
        elements = network.get_generators(attributes=["connected", "voltage_level_id", "energy_source"])
        elements = elements[elements["energy_source"].isin(["SOLAR", "WIND"])]
    else:
        elements = network.get_loads(attributes=["connected", "voltage_level_id"])
    elements = elements[elements["connected"]]

    elements = elements.join(network.get_voltage_levels()[["substation_id"]], on="voltage_level_id")
    elements = elements.join(network.get_substations()[["country"]], on="substation_id")
    elements = elements.reset_index().merge(substation_clusters, how="left", on="substation_id")
    elements["group"] = elements["group"].fillna(elements["country"])

    return {group: list(group_elements["id"]) for group, group_elements in elements.groupby("group")}


def get_component_type(network, contingency_id):
    if contingency_id in network.get_lines().index:
        return "line"
    if contingency_id in network.get_2_windings_transformers().index:
        return "transformer"
    return "group"


class CpfRunner:
    """Holds one ANDES system and runs a continuation power flow on variations of it."""

    def __init__(self, network):
        self.system = pypowsybl_to_andes(network, add_isolation_pins=True)
        self.system.PFlow.run()
        install_fast_cpf(self.system)  # factorize only the sparse Jacobian instead of the bordered one

        self.generators = read_generators(network)
        self.load_ids = list(network.get_loads().index)
        generators = self.generators
        self.generator_target_p_mw = generators["target_p"]
        self.generator_max_p_mw = generators["max_p"]

        self.shunt_names = np.asarray(self.system.Shunt.name.v)
        self.isolation_pin_by_bus_idx = {
            bus_idx: pin_position for pin_position, bus_idx in enumerate(self.system.Slack.bus.v)
            if str(self.system.Slack.name.v[pin_position]).startswith("pin@")}
        self._base_state = self._snapshot_state()

    def _switchable_models(self):
        system = self.system
        return [system.Line, system.Shunt, system.PQ, system.PV, system.Slack]

    @staticmethod
    def _switch_off(model, device_mask):
        """ANDES equations read the effective status ``ue``, which ``u`` only initializes: write both."""
        model.u.v[device_mask] = 0
        model.ue.v[device_mask] = 0

    @staticmethod
    def _switch_on(model, device_position):
        model.u.v[device_position] = 1
        model.ue.v[device_position] = 1

    def _snapshot_state(self):
        system = self.system
        return dict(
            load_p0=system.PQ.p0.v.copy(),
            load_q0=system.PQ.q0.v.copy(),
            generator_p0=system.PV.p0.v.copy(),
            generator_p=system.PV.p.v.copy(),
            status=[(model.u.v.copy(), model.ue.v.copy()) for model in self._switchable_models()],
            dae_x=system.dae.x.copy(),
            dae_y=system.dae.y.copy(),
        )

    def _restore_state(self):
        system, base_state = self.system, self._base_state
        system.PQ.p0.v[:] = base_state["load_p0"]
        system.PQ.q0.v[:] = base_state["load_q0"]
        system.PV.p0.v[:] = base_state["generator_p0"]
        system.PV.p.v[:] = base_state["generator_p"]
        for model, (status, effective_status) in zip(self._switchable_models(), base_state["status"]):
            model.u.v[:] = status
            model.ue.v[:] = effective_status
        system.dae.x[:] = base_state["dae_x"]
        system.dae.y[:] = base_state["dae_y"]
        system.vars_to_models()

    def _discard_cached_factorizations(self):
        """KLU crashes (instead of raising) when it reuses a symbolic factorization of a different sparsity pattern."""
        self.system.PFlow.solver.clear()
        self.system.CPF.solver.clear()
        self.system.CPF._klu_symbolic = None

    def _open_branch(self, branch_id):
        line_names = np.asarray(self.system.Line.name.v)
        self._switch_off(self.system.Line, line_names == branch_id)
        # The conversion adds shunts named "<branch id>(asymmetry 1)", "(magnetizing)", "(open end)"... for a branch
        shunt_belongs_to_branch = np.array([name.startswith(branch_id + "(") for name in self.shunt_names], dtype=bool)
        self._switch_off(self.system.Shunt, shunt_belongs_to_branch)

    def _disconnect_islanded_buses(self):
        """Buses no longer connected to the slack bus lose everything they host (loads, generators, shunts: a lost
        generator is part of the contingency, the generators then follow the lost net load). Each is then pinned by its out of service
        slack, switched on, so that its voltage and angle stay defined and the Jacobian stays regular."""
        system = self.system
        bus_idx_values = list(system.Bus.idx.v)
        position_of_bus_idx = {bus_idx: position for position, bus_idx in enumerate(bus_idx_values)}
        in_service = np.asarray(system.Line.u.v, dtype=bool)
        line_ends = np.array([[position_of_bus_idx[bus_idx] for bus_idx in np.asarray(system.Line.bus1.v)[in_service]],
                              [position_of_bus_idx[bus_idx] for bus_idx in np.asarray(system.Line.bus2.v)[in_service]]])
        bus_count = len(bus_idx_values)
        adjacency = sparse.coo_matrix((np.ones(line_ends.shape[1]), (line_ends[0], line_ends[1])),
                                      shape=(bus_count, bus_count))
        _, component_of_bus = connected_components(adjacency, directed=False)
        slack_bus_positions = [position_of_bus_idx[bus_idx] for bus_idx in system.Slack.bus.v
                               if bus_idx not in self.isolation_pin_by_bus_idx]
        islanded_positions = np.flatnonzero(~np.isin(component_of_bus, component_of_bus[slack_bus_positions]))
        if islanded_positions.size == 0:
            return
        islanded_bus_idx = [bus_idx_values[position] for position in islanded_positions]
        missing_pins = [bus_idx for bus_idx in islanded_bus_idx if bus_idx not in self.isolation_pin_by_bus_idx]
        if missing_pins:
            raise RuntimeError(f"islanded buses {missing_pins} cannot be pinned: no isolation pin")
        base_mva = system.config.mva
        lost_net_load_mw = 0.0  # loads and batteries minus generation, of the devices still in service
        for model, sign in ((system.PQ, 1.0), (system.PV, -1.0)):
            on_islanded_bus = np.isin(np.asarray(model.bus.v), islanded_bus_idx) & (np.asarray(model.ue.v) > 0)
            active_power_pu = system.PQ.p0.v if model is system.PQ else system.PV.p.v
            lost_net_load_mw += sign * active_power_pu[on_islanded_bus].sum() * base_mva
        for model in (system.PQ, system.PV, system.Shunt):
            self._switch_off(model, np.isin(np.asarray(model.bus.v), islanded_bus_idx))
        for bus_idx in islanded_bus_idx:
            self._switch_on(system.Slack, self.isolation_pin_by_bus_idx[bus_idx])
        # The generation follows the lost net load as in the CPF (a lost generator is a load increase)
        self._compensate_with_generation(-lost_net_load_mw)

    def _compensate_with_generation(self, load_increase_mw):
        """Share a load increase (MW, negative for a decrease) between the controllable generators with the rule of
        generation_dispatch.py, from the current state of the ANDES system: the generation follows the load as in the
        CPF, and only what the generators cannot take is left to the slack."""
        system = self.system
        base_mva = system.config.mva
        generator_names = np.asarray(system.PV.name.v)
        load_names = np.asarray(system.PQ.name.v)
        total_load_mw = system.PQ.p0.v[np.isin(load_names, self.load_ids) & (np.asarray(system.PQ.ue.v) > 0)].sum() * base_mva

        generators = self.generators.copy()
        for model, active_power_pu in ((system.PV, system.PV.p.v), (system.PQ, -system.PQ.p0.v)):
            names = pd.Index(model.name.v)
            known = names.isin(generators.index)
            generators.loc[names[known], "target_p"] = active_power_pu[known] * base_mva
            generators.loc[names[known], "connected"] = np.asarray(model.ue.v)[known] > 0
        change_mw, _ = distribute_load_increase(generators, load_increase_mw, total_load_mw)

        change_pu_of_pv = change_mw.reindex(generator_names).fillna(0.0).to_numpy() / base_mva
        system.PV.p0.v[:] += change_pu_of_pv
        system.PV.p.v[:] += change_pu_of_pv
        system.PQ.p0.v[:] -= change_mw.reindex(load_names).fillna(0.0).to_numpy() / base_mva  # negative load

    def _increase_loads(self, load_ids, increase_fraction):
        """Increase the loads of the group, the generation following as in the CPF."""
        load_in_group = np.isin(self.system.PQ.name.v, load_ids)
        added_load_mw = self.system.PQ.p0.v[load_in_group].sum() * increase_fraction * self.system.config.mva
        self.system.PQ.p0.v[load_in_group] *= 1 + increase_fraction
        self.system.PQ.q0.v[load_in_group] *= 1 + increase_fraction
        self._compensate_with_generation(added_load_mw)

    def _increase_generators(self, generator_ids, increase_fraction):
        """Increase wind / solar generators (capped at max_p); the controllable generators decrease in proportion to
        their headroom to compensate. Voltage regulating generators are PV in ANDES, the others PQ (negative load)."""
        base_mva = self.system.config.mva
        added_generation_mw = 0.0
        for generator_id in generator_ids:
            increased_p_mw = min(self.generator_target_p_mw[generator_id] * (1 + increase_fraction),
                                 self.generator_max_p_mw[generator_id])
            added_generation_mw += increased_p_mw - self.generator_target_p_mw[generator_id]
            increased_p_pu = increased_p_mw / base_mva
            self.system.PV.p0.v[np.asarray(self.system.PV.name.v) == generator_id] = increased_p_pu
            self.system.PV.p.v[np.asarray(self.system.PV.name.v) == generator_id] = increased_p_pu
            self.system.PQ.p0.v[np.asarray(self.system.PQ.name.v) == generator_id] = -increased_p_pu
        self._compensate_with_generation(-added_generation_mw)  # more generation is less load to supply

    def _apply(self, kind, element_ids):
        increase_fraction = INCREASE_LOAD_PERCENT / 100.
        if kind == BRANCH_KIND:
            for branch_id in element_ids:
                self._open_branch(branch_id)
            self._disconnect_islanded_buses()
        elif kind == LOAD_GROUP_KIND:
            self._increase_loads(element_ids, increase_fraction)
        else:
            self._increase_generators(element_ids, increase_fraction)

    def run_case(self, kind, case_name, element_ids):
        """Apply the case, run the power flow then the CPF, restore the base case. A case whose power flow or CPF does
        not converge (including an islanded network) gets ``max_lambda = 0``."""
        try:
            self._apply(kind, element_ids)
            self._discard_cached_factorizations()  # switching devices changes the Jacobian's sparsity pattern
            pf_converged = bool(self.system.PFlow.run()) 
            cpf_converged, weak_bus = run_dispatch_cpf(self.system, self.generators, self.load_ids, MAX_LOAD_INCREASE_FRACTION)
            cpf_converged = bool(cpf_converged)
            converged = pf_converged and cpf_converged
            max_lambda = float(self.system.CPF.max_lam) if converged else 0.0
        except Exception as error:  # singular Jacobian, ... ANDES raises various errors on a broken network
            print(f"CPF failed for {case_name}: {error!r}")
            converged, max_lambda, weak_bus = False, 0.0, None
        finally:
            self._restore_state()
        return [case_name, max_lambda, weak_bus, converged]


# Worker side. Pypowsybl networks cannot be pickled: each worker receives the network as an XIIDM string.
_runner = None


def _initialize_worker(network_xiidm):
    global _runner
    andes.config_logger(stream_level=40)
    _runner = CpfRunner(ps.network.load_from_string("network.xiidm", network_xiidm))


def _run_case(case):
    return _runner.run_case(*case)


class CpfContingencyFinder:

    def __init__(self, network, n_jobs=10):
        self.network = network
        self.n_jobs = n_jobs
        if not network.get_buses()["v_mag"].notna().any():
            ps.loadflow.run_ac(network)
        substation_clusters = get_clusters(25)
        self.load_groups = group_elements_by_cluster(network, "load", substation_clusters)
        self.generator_groups = group_elements_by_cluster(network, "generator", substation_clusters)

    def _branch_ids(self, voltage_thresh):
        lines = self.network.get_lines()
        transformers = self.network.get_2_windings_transformers()
        if voltage_thresh > 0:
            nominal_voltage = self.network.get_voltage_levels()["nominal_v"]
            lines = lines[lines["voltage_level1_id"].map(nominal_voltage) > voltage_thresh]
            transformers = transformers[transformers["rated_u1"] > voltage_thresh]
        # return [".ALGR 7 .LIXH 1", ".ALGR 7 .OBER 1", ".ANDU 7 Z.AND 1", ".AVELL72AVELI"]
        return list(lines.index) + list(transformers.index)

    def _cases(self, voltage_thresh):
        cases = [(BRANCH_KIND, branch_id, [branch_id]) for branch_id in self._branch_ids(voltage_thresh)]#[:100]
        cases += [(LOAD_GROUP_KIND, "load" + group, load_ids) for group, load_ids in self.load_groups.items()]
        cases += [(GENERATOR_GROUP_KIND, "gen" + group, generator_ids)
                  for group, generator_ids in self.generator_groups.items()]
        return cases

    def find_contingency(self, voltage_thresh=0):
        """DataFrame indexed by case id (branch id, "load<group>" or "gen<group>"), sorted by ascending max_lambda."""
        cases = self._cases(voltage_thresh)
        print("Starting continuation power flow analysis of", len(cases), "cases")

        if self.n_jobs > 1:
            # Spawn: forking after BLAS / pypowsybl native runtimes were used can hang the children
            with mp.get_context("spawn").Pool(self.n_jobs, initializer=_initialize_worker,
                                              initargs=(self.network.save_to_string("XIIDM"),)) as pool:
                results = list(tqdm(pool.imap_unordered(_run_case, cases, chunksize=4), total=len(cases)))
        else:
            _initialize_worker(self.network.save_to_string("XIIDM"))
            results = [_run_case(case) for case in tqdm(cases)]

        contingencies = pd.DataFrame(results, columns=["id", "max_lambda", "weak bus", "converged"]).set_index("id")
        contingencies["component_type"] = [
            get_component_type(self.network, contingency_id) for contingency_id in contingencies.index]
        return contingencies.sort_values("max_lambda")


if __name__ == "__main__":
    from dotenv import load_dotenv

    load_dotenv()
    net = ps.network.load("temp copy.xiidm")
    finder = CpfContingencyFinder(net, n_jobs=10)#os.cpu_count())
    cpf_contingencies = finder.find_contingency(voltage_thresh=300)
    cpf_contingencies.to_csv("cpf_contingencies.csv")
    print(cpf_contingencies.head(20))
