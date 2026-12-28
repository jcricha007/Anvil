"""Independent textbook CST reference; no upstream FE routines are called."""

import numpy as np
import pytest

from anvil import solve_case
from anvil.cases import rectangular_case


@pytest.mark.parametrize("params", [{}, {"nx": 3, "ny": 2, "length_m": 0.35, "height_m": 0.08,
                                       "young_modulus_pa": 210e9, "poisson_ratio": 0.28,
                                       "thickness_m": 0.008, "force_n": 503}])
def test_against_independent_area_coordinate_assembly(params):
    pytest.importorskip("solidspy")
    case = rectangular_case(**params)
    xy, triangles = np.asarray(case.nodes), np.asarray(case.triangles)
    E, nu, t = case.material.young_modulus_pa, case.material.poisson_ratio, case.thickness_m
    D = E/(1-nu**2)*np.array([[1, nu, 0], [nu, 1, 0], [0, 0, (1-nu)/2]])
    K, F = np.zeros((2*len(xy), 2*len(xy))), np.zeros(2*len(xy))
    elements = []
    for tri in triangles:
        x, y = xy[tri].T
        area2 = np.linalg.det(np.column_stack((np.ones(3), x, y)))
        b = np.array([y[1]-y[2], y[2]-y[0], y[0]-y[1]])/area2
        c = np.array([x[2]-x[1], x[0]-x[2], x[1]-x[0]])/area2
        B = np.zeros((3, 6))
        B[0, 0::2], B[1, 1::2], B[2, 0::2], B[2, 1::2] = b, c, c, b
        dofs = (2*tri[:, None] + [0, 1]).ravel()
        K[np.ix_(dofs, dofs)] += t*(area2/2)*(B.T @ D @ B)
        elements.append((area2/2, B, dofs))
    fixed = np.zeros(len(F), dtype=bool)
    for load in case.loads:
        F[2*load.node:2*load.node+2] += (load.fx_n, load.fy_n)
    for bc in case.constraints:
        fixed[2*bc.node:2*bc.node+2] |= (bc.ux, bc.uy)
    u = np.zeros_like(F)
    u[~fixed] = np.linalg.solve(K[np.ix_(~fixed, ~fixed)], F[~fixed])
    stress = np.array([D @ B @ u[dofs] for _, B, dofs in elements])
    energy = sum(0.5*t*area*(B @ u[dofs]) @ D @ (B @ u[dofs]) for area, B, dofs in elements)
    result = solve_case(case)
    np.testing.assert_allclose(result.displacement_m, u.reshape(-1, 2), rtol=1e-9, atol=1e-14)
    np.testing.assert_allclose(result.element_stress_pa, stress, rtol=1e-8, atol=1e-3)
    np.testing.assert_allclose(result.reaction_n, np.where(fixed, K @ u - F, 0).reshape(-1, 2), atol=1e-7)
    assert result.strain_energy_j == pytest.approx(energy, rel=1e-9)
    assert energy == pytest.approx(0.5*u @ K @ u, rel=1e-9)
    assert energy == pytest.approx(0.5*F @ u, rel=1e-9)
