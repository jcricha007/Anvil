"""Real FEniCSx/preCICE 1D steady conduction participants, single MPI rank."""
import json
import sys
from pathlib import Path
import numpy as np
from mpi4py import MPI
from petsc4py import PETSc
import dolfinx
from dolfinx import fem, mesh
from dolfinx.fem.petsc import LinearProblem
import ufl
import precice
# Copied, hashed alongside this worker; enforces the qualified preCICE runtime.
from coupling_participant import runtime


def main(name):
    identity = runtime()
    if dolfinx.__version__ != "0.11.0" or MPI.COMM_WORLD.size != 1:
        raise RuntimeError("Require FEniCSx 0.11.0 and a single rank per participant.")
    request = json.loads(Path("request.json").read_text())
    left = name == "Dirichlet"
    if name not in {"Dirichlet", "Neumann"}:
        raise ValueError("Unknown thermal participant.")
    length = request["left_length_m"] if left else request["right_length_m"]
    start = 0.0 if left else request["left_length_m"]
    conductivity = request["left_conductivity_w_mk"] if left else request["right_conductivity_w_mk"]
    interface = request["left_length_m"]
    domain = mesh.create_interval(MPI.COMM_SELF, request["cells"], [start, start + length])
    space = fem.functionspace(domain, ("Lagrange", 1))
    x = space.tabulate_dof_coordinates()[:, 0]
    endpoint_tolerance = 128 * np.finfo(float).eps * max(start+length, 1.0)
    outer_dofs = fem.locate_dofs_geometrical(space, lambda p: np.isclose(p[0], start if left else start + length, rtol=0, atol=endpoint_tolerance))
    interface_dofs = fem.locate_dofs_geometrical(space, lambda p: np.isclose(p[0], interface, rtol=0, atol=endpoint_tolerance))
    if len(interface_dofs) != 1 or len(outer_dofs) != 1:
        raise RuntimeError("Unexpected interval endpoint DOF mapping.")
    trial, test = ufl.TrialFunction(space), ufl.TestFunction(space)
    outer_temperature = request["left_temperature_k"] if left else request["right_temperature_k"]
    bcs = [fem.dirichletbc(PETSc.ScalarType(outer_temperature), outer_dofs, space)]
    incoming = fem.Constant(domain, PETSc.ScalarType(request["right_temperature_k"] if left else 0.0))
    a = conductivity * ufl.inner(ufl.grad(trial), ufl.grad(test)) * ufl.dx
    zero = fem.Constant(domain, PETSc.ScalarType(0.0))
    rhs = zero * test * ufl.dx
    if left:
        bcs.append(fem.dirichletbc(incoming, interface_dofs, space))
    else:
        facets = mesh.locate_entities_boundary(domain, 0, lambda p: np.isclose(p[0], interface, rtol=0, atol=endpoint_tolerance))
        tags = mesh.meshtags(domain, 0, facets, np.ones(len(facets), dtype=np.int32))
        rhs += incoming * test * ufl.Measure("ds", domain=domain, subdomain_data=tags)(1)
    problem = LinearProblem(a, rhs, bcs=bcs, petsc_options_prefix="anvil_pair_",
        petsc_options={"ksp_type": "preonly", "pc_type": "lu", "ksp_error_if_not_converged": True})
    participant = precice.Participant(name, "precice-config.xml", 0, 1)
    mesh_name = name + "-Mesh"
    ids = participant.set_mesh_vertices(mesh_name, np.array([[interface, 0.0]]))
    write_name, read_name = ("HeatFlux", "Temperature") if left else ("Temperature", "HeatFlux")
    initial = 0.0 if left else request["right_temperature_k"]
    if participant.requires_initial_data():
        participant.write_data(mesh_name, write_name, ids, np.array([initial]))
    participant.initialize()
    time_s = 0.0
    checkpoint = None
    history = []
    checkpoints = rollbacks = iterations = 0
    order = np.argsort(x)
    while participant.is_coupling_ongoing():
        if participant.requires_writing_checkpoint():
            checkpoint = time_s
            checkpoints += 1
        dt = min(request["time_window_s"], participant.get_max_time_step_size())
        value = float(participant.read_data(mesh_name, read_name, ids, dt)[0])
        incoming.value = PETSc.ScalarType(value)
        solution = problem.solve()
        if problem.solver.getConvergedReason() <= 0:
            raise RuntimeError("Native PETSc solve did not converge.")
        field = solution.x.array.copy()
        temperature = float(field[interface_dofs[0]])
        # P1 gradient in the boundary element; positive flux points in +x.
        adjacent = order[-2:] if left else order[:2]
        flux = float(-conductivity * (field[adjacent[1]] - field[adjacent[0]]) / (x[adjacent[1]] - x[adjacent[0]]))
        outgoing = flux if left else temperature
        participant.write_data(mesh_name, write_name, ids, np.array([outgoing]))
        participant.advance(dt)
        time_s += dt
        iterations += 1
        if participant.requires_reading_checkpoint():
            if checkpoint is None:
                raise RuntimeError("Missing coupling checkpoint.")
            # This model has no transient state: each iteration solves the same
            # steady PDE afresh. Only pseudo-time must be rolled back.
            time_s = checkpoint
            rollbacks += 1
        elif participant.is_time_window_complete():
            history.append({"time_s": time_s, "temperature_k": field[order].tolist(),
                "interface_temperature_k": temperature, "heat_flux_w_m2": flux})
        if iterations > request["windows"] * 201:
            raise RuntimeError("Coupled conduction iteration budget exceeded.")
    participant.finalize()
    result = {**identity, "fenics_version": dolfinx.__version__, "participant": name,
        "positions_m": x[order].tolist(), "history": history, "checkpoints": checkpoints,
        "rollbacks": rollbacks, "iterations": iterations, "finalized": True,
        "scope": "steady_1d_fenics_conduction_two_native_participants"}
    Path(name + ".json").write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")


if __name__ == "__main__":
    main(sys.argv[1])
