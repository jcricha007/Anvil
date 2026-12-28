"""Standalone FEniCSx 0.11 TRI3 conduction worker; no ANVIL dependency."""
import json
from pathlib import Path
import numpy as np
from mpi4py import MPI
from petsc4py import PETSc
import basix.ufl
import dolfinx
from dolfinx import fem, mesh
from dolfinx.fem.petsc import LinearProblem
import ufl


def main():
    if dolfinx.__version__ != "0.11.0" or MPI.COMM_WORLD.size != 1:
        raise RuntimeError("Qualified runtime requires FEniCSx 0.11.0, single rank.")
    request = json.loads(Path("request.json").read_text())
    nodes = np.asarray(request["mesh"]["nodes"], dtype=np.float64)
    cells = np.asarray(request["mesh"]["triangles"], dtype=np.int64)
    domain = mesh.create_mesh(MPI.COMM_SELF, cells,
        basix.ufl.element("Lagrange", "triangle", 1, shape=(2,)), nodes)
    space = fem.functionspace(domain, ("Lagrange", 1))
    coordinates = space.tabulate_dof_coordinates()[:, :2]
    tolerance = 128 * np.finfo(float).eps * max(float(np.abs(nodes).max()), float(np.ptp(nodes, axis=0).max()), 1e-12)
    order = []
    for coordinate in coordinates:
        hits = np.flatnonzero(np.max(np.abs(nodes - coordinate), axis=1) <= tolerance)
        if len(hits) != 1:
            raise RuntimeError("Ambiguous or unmatched FEniCSx vertex coordinate.")
        order.append(int(hits[0]))
    order = np.asarray(order, dtype=np.int64)
    if len(order) != len(nodes) or len(set(order.tolist())) != len(nodes):
        raise RuntimeError("FEniCSx vertex/DOF mapping is not bijective.")
    inverse = np.argsort(order)
    prescribed = {}
    for condition in request["temperatures"]:
        region = condition["region"]
        ids = request["mesh"]["node_regions"][region] if condition["region_kind"] == "nodes" else {
            n for edge in request["mesh"]["edge_regions"][region] for n in edge}
        for node in ids:
            prescribed[int(inverse[node])] = condition["temperature_k"]
    values = fem.Function(space)
    for dof, value in prescribed.items():
        values.x.array[dof] = value
    bc = fem.dirichletbc(values, np.array(sorted(prescribed), dtype=np.int32))
    trial, test = ufl.TrialFunction(space), ufl.TestFunction(space)
    conductivity = request["conductivity_w_mk"]
    thickness = request["thickness_m"]
    a = conductivity * thickness * ufl.inner(ufl.grad(trial), ufl.grad(test)) * ufl.dx
    source = fem.Constant(domain, PETSc.ScalarType(request["heat_source_w_m3"]))
    rhs = source * thickness * test * ufl.dx
    problem = LinearProblem(a, rhs, bcs=[bc], petsc_options_prefix="anvil_conduction_",
        petsc_options={"ksp_type": "preonly", "pc_type": "lu", "ksp_error_if_not_converged": True})
    solution = problem.solve()
    reason = int(problem.solver.getConvergedReason())
    if reason <= 0:
        raise RuntimeError("PETSc did not converge.")
    result = {"backend": "fenicsx", "version": dolfinx.__version__,
        "petsc_version": PETSc.Sys.getVersion(), "converged_reason": reason,
        "temperature_k": solution.x.array[inverse].tolist(), "mpi_size": 1}
    Path("native-result.json").write_text(json.dumps(result, allow_nan=False) + "\n")


if __name__ == "__main__":
    main()
