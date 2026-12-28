"""Exact elastic prism solutions for the installed C3D4 assembler and solver."""
from itertools import permutations

import numpy as np
from scipy.sparse import csr_matrix

from .fitted_elasticity import solve, tangent
from .fitted_mesh import orient
from .helix_connections import Card


def _prism(n):
    # Six compatible tets per cube. Width = height = 10 mm, length = 80 mm.
    shape = (8*n+1, n+1, n+1)
    x = np.indices(shape).reshape(3, -1).T*(.01/n)
    x[:, 1:] -= .005
    steps = np.array([shape[1]*shape[2], shape[2], 1])
    corners = np.indices(np.subtract(shape, 1)).reshape(3, -1).T@steps
    cells = np.vstack([corners[:, None]+np.cumsum([0, *order]) for order in permutations(steps)])
    orient(x*1000, cells, 8000.)
    return x, cells, np.flatnonzero(x[:, 0] == 0.)


def benchmark(n=4, bending=True, *, quadratic=False):
    """End traction sigma_xx = E*k*z or E*epsilon. Poisson ratio zero.

    The exact bending displacement is (k*x*z, 0, -k*x*x/2). Its strain
    field has only epsilon_xx=k*z. It satisfies the fixed end exactly,
    the other four faces are stress free, and its divergence of stress is zero.
    """
    if type(n) is not int or not 1 <= n <= 12:
        raise ValueError("Use one to twelve layers.")
    x, t, fixed = _prism(n)
    if quadratic:
        from .fitted_quadratic import elevate
        x, t = elevate(x, t)
        fixed = np.flatnonzero(x[:, 0] == 0.)
    card = Card(name="isotropic benchmark", E_GPa=70., nu=0., density_kg_m3=2700.)
    bodies = [dict(name="prism", start=0, end=len(x), first=0, stop=len(t))]
    matrix = tangent(x, t, bodies, {"prism": card}, csr_matrix((0, len(x))), np.zeros(0))
    end = np.isclose(x[:, 0], .08)
    corners = t[:, :4]
    tip = corners[end[corners].sum(axis=1) == 3]
    face = tip[end[tip]].reshape(-1, 3)
    strain = .02*x[:, 2] if bending else np.full(len(x), .0001)
    traction = strain[face]*70.e9
    # Integrate the linear end traction against the triangular shape functions.
    weights = (.01/n)**2/24*(traction+traction.sum(axis=1, keepdims=True))
    force = np.zeros_like(x)
    if quadratic:
        from .solids import TRI_Q
        from .fitted_pressure import boundary
        faces = boundary(t)
        faces = faces[end[faces].all(axis=1)]
        for bary, w in TRI_Q:
            l = np.array(bary)
            N = np.r_[l*(2*l-1), 4*l*np.roll(l, -1)]
            stress = 70.e9*(strain[faces]@N)
            np.add.at(force[:, 0], faces.ravel(), (stress[:, None]*N*w*(.01/n)**2).ravel())
    else:
        np.add.at(force[:, 0], face.ravel(), weights.ravel())
    u = solve(matrix, force, fixed)
    exact = np.zeros_like(x)
    exact[:, 0] = strain*x[:, 0]
    if bending:
        exact[:, 2] = -.01*x[:, 0]**2
    reference = .5*70.e9*.08*(.02**2*.01**4/12 if bending else .0001**2*.01**2)
    if not np.isclose(np.sum(force*exact)*.5, reference, rtol=1.e-12, atol=0.):
        raise ValueError("The applied benchmark tractions do not reproduce exact work.")
    energy = float(np.sum(force*u)*.5)
    component = 2 if bending else 0
    return dict(layers=n, cells=len(t), exact_energy_j=reference, energy_j=energy,
                exact_end_m=float(exact[end, component].mean()), end_m=float(u[end, component].mean()),
                energy_relative_error=abs(energy/reference-1),
                displacement_relative_l2=float(np.linalg.norm(u-exact)/np.linalg.norm(exact)))


def quadratic_reference():
    """Use ANVIL's existing C3D10 native solver on the same one-layer prism."""
    import json
    from tempfile import TemporaryDirectory
    from .solids import EDGES, FACES, SolidCase, SolidMesh, surface_quadrature
    from .calculix import solve_solid

    x, tet, _ = _prism(1)
    edges = np.sort(tet[:, EDGES].reshape(-1, 2), axis=1)
    unique, ids = np.unique(edges, axis=0, return_inverse=True)
    nodes = np.vstack((x, x[unique].mean(axis=1)))
    cells = np.column_stack((tet, len(x)+ids.reshape(len(tet), 6)))
    end = np.isclose(nodes[:, 0], .08)
    tip = [(e, f+1) for e, row in enumerate(cells) for f, mask in enumerate(FACES)
           if end[row[list(mask)]].all()]
    mesh = SolidMesh(nodes=nodes.tolist(), tetrahedra=cells.tolist(), face_regions={"end": tip})
    load = np.zeros(len(nodes))
    for pair in tip:
        for indices, N, normal, weight in surface_quadrature(mesh, pair):
            z = N@nodes[indices, 2]
            load[indices] += N*(70.e9*.02*z*weight*np.linalg.norm(normal))
    case = SolidCase(mesh=mesh, material=dict(young_modulus_pa=70.e9, poisson_ratio=0.),
                     supports=[dict(node=int(n)) for n in np.flatnonzero(nodes[:, 0] == 0.)],
                     forces=[dict(node=i, force_n=[float(v), 0., 0.]) for i, v in enumerate(load) if abs(v) > 1.e-12])
    with TemporaryDirectory(prefix="anvil-bending-") as tmp:
        folder = solve_solid(case, tmp)
        raw = json.loads((folder/"native-results.json").read_bytes())
    u = np.array(raw["displacement_m"])
    exact = np.zeros_like(nodes)
    exact[:, 0] = .02*nodes[:, 0]*nodes[:, 2]
    exact[:, 2] = -.01*nodes[:, 0]**2
    return dict(cells=len(tet), nodes=len(nodes), end_m=float(u[end, 2].mean()),
                exact_end_m=float(exact[end, 2].mean()),
                displacement_relative_l2=float(np.linalg.norm(u-exact)/np.linalg.norm(exact)))
