"""
Copyright (c) 2026, RTE (https://www.rte-france.com)
See AUTHORS.md
SPDX-License-Identifier: MPL-2.0
This file is part of Twin-CR, a platform for real-time cyber-physical
co-simulation of power systems.

Voltage stability indices of a solved ANDES power flow, to flag the cases worth a continuation power flow (CPF)
(see cpf_contingency_finder.py). They are computed on the state the CPF starts from (after the contingency, the power
flow converged) and along the loading direction the CPF is going to follow, so they are cheap: they reuse one sparse LU
of the power flow Jacobian ``J`` (the ANDES algebraic Jacobian ``gy``, whose rows / columns are ordered like the
algebraic variables: bus angles, bus voltages, generator Q, slack P / Q, ...).

1. Directional sensitivity (tangent vector). The loading is ``x(lambda)`` with ``J dx/dlambda = -dg/dlambda``, where
   ``dg/dlambda`` is the CPF direction (``p0_target``, ``q0_target``, ``pg_target`` of ``CPF.run``). A large voltage
   slope ``dV/dlambda`` means the voltages react strongly to the stress of this very case: the nose is close.
   ``tangent_voltage_norm`` is the 2-norm of ``dV/dlambda`` over the buses with a free voltage (pu per unit lambda).

2. Modal analysis of the reduced Jacobian (Gao, Morison, Kundur). ``J_R`` is the Schur complement of ``J`` on the
   voltages of the PQ buses (every other algebraic variable eliminated, so generators, slack and the isolation pins of
   islanded buses are handled by the equations themselves). Its smallest eigenvalue ``mu`` goes to zero at the
   saddle-node bifurcation. Since ``inv(J_R)`` is the PQ-voltage block of ``inv(J)``, the eigenpairs come from ARPACK
   on that operator with the LU of ``J`` only. ``mu`` is not linear in MW margin, only its ranking is meaningful.
   The bus participation factors (right x left eigenvector, summing to 1) give the buses driving the critical mode.

Both combine: the first-order variation of ``mu`` along the CPF direction is
``dmu/dlambda = -dnu/dlambda / nu**2`` (``nu = 1/mu``, ``dnu/dlambda = -c' dJ a / (w' xi)``, ``a = inv(J) P' xi``,
``c = inv(J)' P' w``, ``dJ`` = finite difference of ``J`` along the tangent), and near a saddle-node
``mu**2`` is linear in lambda, hence ``lambda_estimate = -mu / (2 dmu/dlambda)``, a (rough) margin estimate in the
CPF lambda unit. The globally smallest mode is often a local one that the stress of a case never excites (it is the same
for every case): the modes are therefore ranked by how much the CPF direction excites them (component of ``dV/dlambda``
on the mode, with the left eigenvector), and the sensitivity is taken on the excited mode.

Q limits are not part of any of these (as in the ANDES CPF of this repository, generators keep their voltage).
"""

import numpy as np
import scipy.sparse as sparse
import scipy.sparse.linalg as sparse_linalg

JACOBIAN_FINITE_DIFFERENCE_STEP = 1e-6  # lambda step of the finite difference of J and dg/dlambda
CRITICAL_MODE_COUNT = 8                 # smallest modes of the reduced Jacobian computed by ARPACK
EIGENVALUE_MATCH_TOLERANCE = 1e-6       # relative, between the right and left eigenvalues

NOT_COMPUTED = {
    "tangent_voltage_norm": np.nan, "tangent_voltage_max": np.nan, "tangent_weak_bus": None,
    "min_eigenvalue": np.nan, "excited_eigenvalue": np.nan, "participation_bus": None, "eigenvalue_slope": np.nan,
    "lambda_estimate": np.nan, "lambda_estimate_min": np.nan,
}


def _jacobian(system):
    """Power flow Jacobian at the current state, as a scipy CSC matrix."""
    system.vars_to_models()
    system.j_update(system.PFlow.models)
    gy = system.dae.gy
    size = system.dae.m
    return sparse.coo_matrix((np.array(gy.V).ravel(), (np.array(gy.I).ravel(), np.array(gy.J).ravel())),
                             shape=(size, size)).tocsc()


def _residual(system):
    """Algebraic residual ``g`` at the current state and parameters (same evaluation as ``CPF._fg_update``)."""
    models = system.PFlow.models
    system.dae.clear_fg()
    system.l_update_var(models, niter=0, err=1.0)
    system.s_update_var(models)
    system.f_update(models)
    system.g_update(models)
    system.l_update_eq(models, niter=0)
    system.fg_to_dae()
    return np.array(system.dae.g).ravel().copy()


def _free_voltage_buses(system):
    """Positions (in ``system.Bus``) of the PQ buses: no generator and no slack in service."""
    bus_idx = np.asarray(system.Bus.idx.v)
    regulated = np.zeros(bus_idx.size, dtype=bool)
    for model in (system.PV, system.Slack):
        regulated |= np.isin(bus_idx, np.asarray(model.bus.v)[np.asarray(model.ue.v) > 0])
    return np.flatnonzero(~regulated)


class _LoadingDirection:
    """Sets the loading ``lambda`` of a CPF direction on the ANDES parameters, and restores the base case."""

    def __init__(self, system, p0_target, q0_target, pg_target):
        self.system = system
        self.base = (system.PQ.p0.v.copy(), system.PQ.q0.v.copy(), system.PV.p.v.copy())
        self.delta = (np.asarray(p0_target) - self.base[0], np.asarray(q0_target) - self.base[1],
                      np.asarray(pg_target) - self.base[2])
        self.base_y = system.dae.y.copy()
        self.vcmp_enabled = system.PQ.vcmp.enable

    def __enter__(self):
        self.system.PQ.vcmp.enable = False  # as in the CPF: loads stay constant P / Q
        return self

    def set(self, loading):
        system = self.system
        system.PQ.p0.v[:] = self.base[0] + loading * self.delta[0]
        system.PQ.q0.v[:] = self.base[1] + loading * self.delta[1]
        system.PV.p.v[:] = self.base[2] + loading * self.delta[2]

    def __exit__(self, *exception_info):
        system = self.system
        self.set(0.0)
        system.dae.y[:] = self.base_y
        system.vars_to_models()
        system.PQ.vcmp.enable = self.vcmp_enabled


def _solve(lu, right_hand_side, transposed=False):
    """LU solve of a real matrix, also for a complex right-hand side."""
    trans = "T" if transposed else "N"
    if np.iscomplexobj(right_hand_side):
        return lu.solve(np.ascontiguousarray(right_hand_side.real), trans) \
            + 1j * lu.solve(np.ascontiguousarray(right_hand_side.imag), trans)
    return lu.solve(right_hand_side, trans)


def _dominant_modes(operator, mode_count):
    """Eigenvalues / right eigenvectors (columns) of largest modulus, dominant first."""
    mode_count = min(mode_count, operator.shape[0] - 2)
    eigenvalues, eigenvectors = sparse_linalg.eigs(operator, k=mode_count, which="LM", v0=np.ones(operator.shape[0]))
    order = np.argsort(-np.abs(eigenvalues))
    return eigenvalues[order], eigenvectors[:, order]


def compute_voltage_indices(system, p0_target, q0_target, pg_target, mode_count=CRITICAL_MODE_COUNT, only_voltage_tangent=False):
    """
    Indices of the solved power flow of ``system`` along the CPF direction given by the targets (arguments of
    ``CPF.run``, e.g. from ``continuation_powerflow.dispatch_targets``). The state of ``system`` is left unchanged.

    Returns a dict (NaN / None for what could not be computed: singular Jacobian, ARPACK not converged):
    ``tangent_voltage_norm``, ``tangent_voltage_max`` (pu per lambda), ``tangent_weak_bus`` (bus of the largest
    voltage slope); ``min_eigenvalue`` (modulus of the smallest eigenvalue of the reduced Jacobian);
    among the ``mode_count`` smallest modes, the one the direction excites most (largest component of ``dV/dlambda``):
    ``excited_eigenvalue``, ``participation_bus`` (largest participation), ``eigenvalue_slope`` (``dmu/dlambda``,
    negative when ``mu`` goes to zero) and ``lambda_estimate`` (inf if ``mu`` does not go to zero along the
    direction); ``lambda_estimate_min``: the smallest ``lambda_estimate`` over the modes.
    """
    indices = dict(NOT_COMPUTED)
    free_buses = _free_voltage_buses(system)
    if free_buses.size < 3:
        return indices
    voltage_address = np.asarray(system.Bus.v.a)
    free_addresses = voltage_address[free_buses]
    bus_names = np.asarray(system.Bus.name.v)
    size = system.dae.m

    try:
        with _LoadingDirection(system, p0_target, q0_target, pg_target) as direction:
            jacobian = _jacobian(system)
            lu = sparse_linalg.splu(jacobian)

            # 1. Tangent along the direction: J t = -dg/dlambda (finite difference, as the CPF does)
            residual_base = _residual(system)
            direction.set(JACOBIAN_FINITE_DIFFERENCE_STEP)
            residual_step = _residual(system)
            direction.set(0.0)
            tangent = lu.solve(-(residual_step - residual_base) / JACOBIAN_FINITE_DIFFERENCE_STEP)
            voltage_slope = np.abs(tangent[free_addresses])
            indices["tangent_voltage_norm"] = float(np.linalg.norm(voltage_slope))
            indices["tangent_voltage_max"] = float(voltage_slope.max())
            indices["tangent_weak_bus"] = bus_names[free_buses[np.argmax(voltage_slope)]]

            if not only_voltage_tangent:
                # 2. Modes of the reduced Jacobian, through the largest ones of its inverse (PQ voltage block of inv(J))
                def restrict(vector):
                    return np.ravel(vector)[free_addresses]

                def embed(vector):
                    full = np.zeros(size, dtype=np.result_type(vector, float))
                    full[free_addresses] = np.ravel(vector)
                    return full

                free_count = free_addresses.size
                inverse_reduced = sparse_linalg.LinearOperator(
                    (free_count, free_count), dtype=float,
                    matvec=lambda vector: restrict(_solve(lu, embed(vector))),
                    rmatvec=lambda vector: restrict(_solve(lu, embed(vector), transposed=True)))
                transposed_operator = sparse_linalg.LinearOperator(
                    (free_count, free_count), dtype=float, matvec=inverse_reduced.rmatvec, rmatvec=inverse_reduced.matvec)
                inverse_eigenvalues, right_vectors = _dominant_modes(inverse_reduced, mode_count)
                left_inverse_eigenvalues, left_vectors = _dominant_modes(transposed_operator, mode_count)
                indices["min_eigenvalue"] = float(1.0 / np.abs(inverse_eigenvalues[0]))

                modes = []  # (inverse eigenvalue, right vector, left vector) of the modes found by both runs
                for inverse_eigenvalue, right_vector in zip(inverse_eigenvalues, right_vectors.T):
                    for candidate, left_vector in zip(left_inverse_eigenvalues, left_vectors.T):
                        if abs(candidate - inverse_eigenvalue) <= EIGENVALUE_MATCH_TOLERANCE * abs(inverse_eigenvalue):
                            modes.append((inverse_eigenvalue, right_vector, left_vector))
                            break
                        if abs(np.conj(candidate) - inverse_eigenvalue) <= EIGENVALUE_MATCH_TOLERANCE * abs(inverse_eigenvalue):
                            modes.append((inverse_eigenvalue, right_vector, np.conj(left_vector)))
                            break
                if not modes:
                    return indices

                # The mode excited by the direction: largest component of the voltage response ``dV/dlambda`` on a mode
                voltage_response = tangent[free_addresses]
                excitation = [abs(np.dot(left_vector, voltage_response) / np.dot(left_vector, right_vector))
                            for _, right_vector, left_vector in modes]
                excited = int(np.argmax(excitation))
                indices["excited_eigenvalue"] = float(1.0 / np.abs(modes[excited][0]))
                _, excited_right, excited_left = modes[excited]
                participation = np.real(excited_right * excited_left / np.dot(excited_left, excited_right))
                indices["participation_bus"] = bus_names[free_buses[np.argmax(np.abs(participation))]]

                # 3. Variation of each eigenvalue along the tangent: dJ by finite difference of J along (t, lambda)
                system.dae.y[:] = direction.base_y + JACOBIAN_FINITE_DIFFERENCE_STEP * tangent
                direction.set(JACOBIAN_FINITE_DIFFERENCE_STEP)
                jacobian_variation = (_jacobian(system) - jacobian) / JACOBIAN_FINITE_DIFFERENCE_STEP
                direction.set(0.0)
                system.dae.y[:] = direction.base_y

                lambda_estimates = []
                for inverse_eigenvalue, right_vector, left_vector in modes:
                    right_response = _solve(lu, embed(right_vector))
                    left_response = _solve(lu, embed(left_vector), transposed=True)
                    inverse_eigenvalue_slope = -np.dot(left_response, jacobian_variation @ right_response) \
                        / np.dot(left_vector, right_vector)
                    eigenvalue = np.real(1.0 / inverse_eigenvalue)
                    eigenvalue_slope = np.real(-inverse_eigenvalue_slope / inverse_eigenvalue ** 2)
                    distance_ratio = -eigenvalue / eigenvalue_slope  # lambda to reach mu = 0 if mu were linear
                    lambda_estimates.append(distance_ratio / 2.0 if distance_ratio > 0 else np.inf)
                    if len(lambda_estimates) == excited + 1:
                        indices["eigenvalue_slope"] = float(eigenvalue_slope)
                indices["lambda_estimate"] = float(lambda_estimates[excited])
                indices["lambda_estimate_min"] = float(min(lambda_estimates))
    except (RuntimeError, ArithmeticError, sparse_linalg.ArpackNoConvergence, sparse_linalg.ArpackError):
        pass  # singular Jacobian / no convergence: keep what was computed, the rest stays NaN
    return indices
