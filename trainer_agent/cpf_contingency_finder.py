"""
Copyright (c) 2026, RTE (https://www.rte-france.com)
See AUTHORS.md
SPDX-License-Identifier: MPL-2.0
This file is part of Twin-CR, a platform for real-time cyber-physical
co-simulation of power systems.

Continuation power flow (ANDES) on every N-1 branch contingency and on the load / generator group increases.
For each case the maximum loading factor ``max_lambda`` is returned (lambda = 1 means a load increase of
``MAX_LOAD_INCREASE_FRACTION``, followed by the generation as in generation_dispatch.py): the smaller it is, the closer the case is to voltage collapse.
The CPF only increases the loads concerned by the case: those of a load group, the wind / solar generators of a
generator group (the controllable generators compensate in proportion to their headroom, instead of the slack), and for
a branch contingency the loads electrically close to the branch.

The pypowsybl network is converted to ANDES once per worker. A contingency is applied by opening the branch in ANDES
(and the shunts that the conversion created for it), a group increase by changing the setpoints of its elements; the
base case is restored after each case.
"""

import functools
import multiprocessing as mp
import os

import andes
import numpy as np
import scipy.sparse as sparse
from scipy.sparse.csgraph import connected_components, dijkstra
import pandas as pd
import pypowsybl as ps

from tqdm import tqdm

from clusters import get_clusters
from andes_voltage_indices import NOT_COMPUTED, compute_voltage_indices
from continuation_powerflow import dispatch_targets, run_dispatch_cpf
from fast_cpf import install_fast_cpf
from generation_dispatch import MAX_LOAD_INCREASE_FRACTION, distribute_load_increase, read_generators
from pypowsybl_to_andes import pypowsybl_to_andes

# Electrical distance between buses: shortest path where crossing a branch costs -ln of the voltage divider it forms
# (see _build_impedance_graph), i.e. -ln of the voltage attenuation, dimensionless and so independent of the voltage level.
# A branch contingency increases the loads within MAX_ELECTRICAL_DISTANCE of its ends, and at least
# MIN_LOADS_NEAR_BRANCH loads.
MAX_ELECTRICAL_DISTANCE = 10.0
MIN_LOADS_NEAR_BRANCH = 5
# Group cases that do not restrict the CPF to the group: the group first changes by this fixed increase (the generation
# following), then the CPF increases all the loads.
INCREASE_LOAD_PERCENT = 30

BRANCH_KIND = "branch"  # branch outage, all the loads are increased
BRANCH_LOAD_GROUP_KIND = "branch_load_group"  # branch outage, only the loads close to the branch are increased
NEARBY_LOADS_KIND = "nearby_loads"  # the loads close to a branch, branch left in service: isolates the effect of the loads
LOAD_GROUP_KIND = "load_group"
GENERATOR_GROUP_KIND = "generator_group"

# Kinds of cases to build (CpfContingencyFinder.build_cases). The branch kind of a case depends on the load increase mode.
CASE_KIND_BRANCH = "branch"
CASE_KIND_LOAD_GROUP = LOAD_GROUP_KIND
CASE_KIND_GENERATOR_GROUP = GENERATOR_GROUP_KIND
ALL_CASE_KINDS = (CASE_KIND_BRANCH, CASE_KIND_LOAD_GROUP, CASE_KIND_GENERATOR_GROUP)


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

    def __init__(self, network, compute_indices=True, increase_nearby_loads_only=True):
        self.compute_indices = compute_indices  # voltage stability indices (andes_voltage_indices.py) of each case
        self.increase_nearby_loads_only = increase_nearby_loads_only  # the CPF of a group case increases only the group
        self.system = pypowsybl_to_andes(network, add_isolation_pins=True)
        self.system.PFlow.run()
        install_fast_cpf(self.system)  # factorize only the sparse Jacobian instead of the bordered one

        self.generators = read_generators(network)
        self.load_ids = list(network.get_loads().index)
        self.generator_target_p_mw = self.generators["target_p"]
        self.generator_max_p_mw = self.generators["max_p"]

        self.shunt_names = np.asarray(self.system.Shunt.name.v)
        self.isolation_pin_by_bus_idx = {
            bus_idx: pin_position for pin_position, bus_idx in enumerate(self.system.Slack.bus.v)
            if str(self.system.Slack.name.v[pin_position]).startswith("pin@")}
        self._build_impedance_graph()
        self._base_state = self._snapshot_state()

    def _build_impedance_graph(self):
        """Directed graph of the base case for the electrical distance. Moving from bus i to its neighbour j costs
        ``-ln(|Y_ij| / |Y_jj|)``: the voltage divider of a current injected at i, i.e. the share of j's admittance carried
        by the branches towards i. It is dimensionless, so a 63 kV bus is as far from its neighbours as a 400 kV bus
        (unlike impedances in pu on a common base), and the sum along a path is -ln of the voltage attenuation."""
        system = self.system
        self.position_of_bus_idx = {bus_idx: position for position, bus_idx in enumerate(system.Bus.idx.v)}
        bus_count = len(self.position_of_bus_idx)
        admittance = system.build_ybus()
        ybus = sparse.coo_matrix((np.array(admittance.V).ravel(),
                                  (np.array(admittance.I).ravel(), np.array(admittance.J).ravel())),
                                 shape=(bus_count, bus_count)).tocsr()
        diagonal_magnitude = np.maximum(np.abs(ybus.diagonal()), 1e-12)
        coupling = sparse.coo_matrix(ybus - sparse.diags(ybus.diagonal()))  # branches only
        coupling.eliminate_zeros()
        # Entry (i, j) of a directed csgraph is the cost of the edge i -> j: the destination j's diagonal is used.
        # The ratio is capped below 1 so that every edge has a strictly positive cost (explicit zeros are ambiguous).
        voltage_ratio = np.clip(np.abs(coupling.data) / diagonal_magnitude[coupling.col], 1e-12, 1.0 - 1e-9)
        self.impedance_graph = sparse.coo_matrix((-np.log(voltage_ratio), (coupling.row, coupling.col)),
                                                 shape=(bus_count, bus_count)).tocsr()

    def _electrical_distance_from_buses(self, source_bus_positions):
        """Electrical distance of every bus to the closest of the source buses."""
        return dijkstra(self.impedance_graph, directed=True, indices=list(source_bus_positions)).min(axis=0)

    def _loads_near_branches(self, branch_ids):
        """Loads still in service close to the ends of the branches (electrical distance), None if the branches have no
        usable end or no load in service (the case is then flagged, not run)."""
        system = self.system
        is_branch = np.isin(np.asarray(system.Line.name.v), list(branch_ids))
        end_positions = [self.position_of_bus_idx[bus_idx]
                         for bus_idx in np.concatenate([np.asarray(system.Line.bus1.v)[is_branch],
                                                        np.asarray(system.Line.bus2.v)[is_branch]])]
        bus_distance = self._electrical_distance_from_buses(end_positions)

        is_candidate = (np.isin(np.asarray(system.PQ.name.v), self.load_ids) & (np.asarray(system.PQ.ue.v) > 0)
                        & (system.PQ.p0.v > 0))
        candidate_positions = np.flatnonzero(is_candidate)
        load_distance = bus_distance[[self.position_of_bus_idx[bus_idx]
                                      for bus_idx in np.asarray(system.PQ.bus.v)[candidate_positions]]]
        if not np.isfinite(load_distance).any():
            return None
        closest_first = np.argsort(load_distance)
        selected_count = max(int((load_distance <= MAX_ELECTRICAL_DISTANCE).sum()), MIN_LOADS_NEAR_BRANCH)
        selected = closest_first[:selected_count]
        selected = selected[np.isfinite(load_distance[selected])]
        return list(np.asarray(system.PQ.name.v)[candidate_positions[selected]])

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
        if kind in (BRANCH_KIND, BRANCH_LOAD_GROUP_KIND):
            for branch_id in element_ids:
                self._open_branch(branch_id)
            self._disconnect_islanded_buses()
        elif not self.increase_nearby_loads_only:  # fixed increase of the group, then the CPF increases all the loads
            if kind == LOAD_GROUP_KIND:
                self._increase_loads(element_ids, increase_fraction)
            elif kind == GENERATOR_GROUP_KIND:
                self._increase_generators(element_ids, increase_fraction)

    def run_case(self, kind, case_name, element_ids, run_cpf=True):
        """Apply the case, run the power flow then the CPF, restore the base case. With ``run_cpf=False`` only the power
        flow and the voltage indices are computed (screening): ``max_lambda`` is NaN and ``converged`` is the power flow's. A case whose power flow or CPF does
        not converge (including an islanded network) gets ``max_lambda = 0``. A BRANCH_LOAD_GROUP_KIND case with no load close to the
        branch is not run: it is flagged ``no_nearby_load`` and gets ``max_lambda = NaN`` (not to be mistaken for a collapse,
        nor replaced by an increase of all the loads)."""
        pf_converged, indices, no_nearby_load = False, dict(NOT_COMPUTED), False
        try:
            self._apply(kind, element_ids)
            if kind in (BRANCH_LOAD_GROUP_KIND, NEARBY_LOADS_KIND):
                increased_load_ids = self._loads_near_branches(element_ids)
                if increased_load_ids is None:
                    no_nearby_load = True
                    return {"id": case_name, "kind": kind, "max_lambda": np.nan, "weak_bus": None, "converged": False,
                            "pf_converged": False, "no_nearby_load": True, **indices}
            self._discard_cached_factorizations()  # switching devices changes the Jacobian's sparsity pattern
            pf_converged = bool(self.system.PFlow.run())
            # The CPF itself increases only the loads concerned: those of the group, or those close to the branch
            if kind == LOAD_GROUP_KIND and self.increase_nearby_loads_only:
                increased_load_ids = element_ids
            elif kind not in (BRANCH_LOAD_GROUP_KIND, NEARBY_LOADS_KIND):
                increased_load_ids = None  # all the loads
            increased_generator_ids = (element_ids if kind == GENERATOR_GROUP_KIND and self.increase_nearby_loads_only
                                       else None)
            targets = dispatch_targets(self.system, self.generators, self.load_ids, MAX_LOAD_INCREASE_FRACTION,
                                       increased_load_ids, increased_generator_ids)
            if self.compute_indices and pf_converged:
                indices = compute_voltage_indices(self.system, *targets, only_voltage_tangent=True)
            if run_cpf:
                cpf_converged, weak_bus = run_dispatch_cpf(self.system, self.generators, self.load_ids,
                                                           MAX_LOAD_INCREASE_FRACTION, increased_load_ids,
                                                           increased_generator_ids, targets=targets)
                converged = pf_converged and bool(cpf_converged)
                max_lambda = float(self.system.CPF.max_lam) if converged else 0.0
            else:
                converged, max_lambda, weak_bus = pf_converged, np.nan, None
        except Exception as error:  # singular Jacobian, ... ANDES raises various errors on a broken network
            print(f"CPF failed for {case_name}: {error!r}")
            converged, max_lambda, weak_bus = False, 0.0, None
        finally:
            self._restore_state()
        return {"id": case_name, "kind": kind, "max_lambda": max_lambda, "weak_bus": weak_bus, "converged": converged,
                "pf_converged": pf_converged, "no_nearby_load": no_nearby_load, **indices}


# Worker side. Pypowsybl networks cannot be pickled: each worker receives the network as an XIIDM string.
_runner = None


def _initialize_worker(network_xiidm, compute_indices, increase_nearby_loads_only):
    global _runner
    andes.config_logger(stream_level=40)
    _runner = CpfRunner(ps.network.load_from_string("network.xiidm", network_xiidm), compute_indices,
                         increase_nearby_loads_only)


def _run_case(case, run_cpf=True):
    return _runner.run_case(*case, run_cpf=run_cpf)


class CpfContingencyFinder:

    def __init__(self, network, n_jobs=10, compute_indices=True, increase_nearby_loads_only=False):
        """``increase_nearby_loads_only``: if True, a branch contingency increases only the loads close to the branch
        (BRANCH_LOAD_GROUP_KIND) and a group case only its own loads / wind and solar generators. If False, a branch
        contingency increases all the loads (BRANCH_KIND) and a group case first applies the fixed increase
        INCREASE_LOAD_PERCENT to its elements, then the CPF increases all the loads."""
        self.network = network
        self.increase_nearby_loads_only = increase_nearby_loads_only
        self.n_jobs = n_jobs
        self.compute_indices = compute_indices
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

    def build_cases(self, voltage_thresh=0, without_outage=False, kinds=ALL_CASE_KINDS):
        """Cases ``(kind, case id, element ids)`` of the requested ``kinds`` (CASE_KIND_* constants). The branch cases
        are of kind BRANCH_LOAD_GROUP_KIND if ``increase_nearby_loads_only``, else BRANCH_KIND."""
        cases = []
        if CASE_KIND_BRANCH in kinds:
            branch_kind = BRANCH_LOAD_GROUP_KIND if self.increase_nearby_loads_only else BRANCH_KIND
            branch_ids = self._branch_ids(voltage_thresh)
            cases += [(branch_kind, branch_id, [branch_id]) for branch_id in branch_ids]
            if without_outage and self.increase_nearby_loads_only:  # nothing to compare with when all loads are increased
                cases += [(NEARBY_LOADS_KIND, NEARBY_LOADS_KIND + branch_id, [branch_id]) for branch_id in branch_ids]
        if CASE_KIND_LOAD_GROUP in kinds:
            cases += [(LOAD_GROUP_KIND, "load" + group, load_ids) for group, load_ids in self.load_groups.items()]
        if CASE_KIND_GENERATOR_GROUP in kinds:
            cases += [(GENERATOR_GROUP_KIND, "gen" + group, generator_ids)
                      for group, generator_ids in self.generator_groups.items()]
        return cases

    def run_cases(self, cases, run_cpf=True):
        """Run the cases (see ``build_cases``). DataFrame indexed by case id: sorted by ascending max_lambda, or, when
        ``run_cpf=False`` (voltage indices only, see ``CpfRunner.run_case``), by descending tangent_voltage_norm."""
        print("Starting", "continuation power flow" if run_cpf else "voltage index screening", "of", len(cases), "cases")
        run_case = functools.partial(_run_case, run_cpf=run_cpf)
        network_xiidm = self.network.save_to_string("XIIDM")

        if self.n_jobs > 1:
            # Spawn: forking after BLAS / pypowsybl native runtimes were used can hang the children
            with mp.get_context("spawn").Pool(self.n_jobs, initializer=_initialize_worker,
                                              initargs=(network_xiidm, self.compute_indices,
                                                        self.increase_nearby_loads_only)) as pool:
                results = list(tqdm(pool.imap_unordered(run_case, cases, chunksize=4), total=len(cases)))
        else:
            _initialize_worker(network_xiidm, self.compute_indices, self.increase_nearby_loads_only)
            results = [run_case(case) for case in tqdm(cases)]

        contingencies = pd.DataFrame(results).set_index("id")
        contingencies["component_type"] = [
            get_component_type(self.network, contingency_id) for contingency_id in contingencies.index]
        if run_cpf:
            return contingencies.sort_values("max_lambda")
        return contingencies.sort_values("tangent_voltage_norm", ascending=False)

    def find_contingency(self, voltage_thresh=0, without_outage=False, kinds=ALL_CASE_KINDS, run_cpf=True):
        """DataFrame indexed by case id (branch id, "load<group>" or "gen<group>"), see ``run_cases``.

        ``without_outage``: also run each branch's nearby loads with the branch in service (kind NEARBY_LOADS_KIND): the
        difference with the branch's ``max_lambda`` is the effect of the outage."""
        return self.run_cases(self.build_cases(voltage_thresh, without_outage, kinds), run_cpf)


if __name__ == "__main__":
    from dotenv import load_dotenv

    load_dotenv()
    net = ps.network.load("temp copy.xiidm")
    finder = CpfContingencyFinder(net, n_jobs=10)#os.cpu_count())
    cpf_contingencies = finder.find_contingency(voltage_thresh=300, without_outage=True, kinds=(CASE_KIND_LOAD_GROUP,))
    cpf_contingencies.to_csv("cpf_contingencies.csv")
    print(cpf_contingencies.head(20))
