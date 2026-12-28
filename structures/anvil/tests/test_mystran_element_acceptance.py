"""Real optional MYSTRAN 19 element benchmarks. No synthetic process fallback."""

import json
import os
from pathlib import Path

import numpy as np
import pytest

from anvil.archives import read_run
from anvil.cases import rectangular_case
from anvil.models import AnalysisCase
from anvil.mystran_native import check_mystran
from anvil.regions import build_region_case, read_mesh_project

pytestmark = pytest.mark.skipif(not os.environ.get("ANVIL_MYSTRAN_EXECUTABLE"),
    reason="Native element acceptance requires ANVIL_MYSTRAN_EXECUTABLE")


def pure_shear_case():
    """Exact affine shear, with consistent boundary tractions (no FE assembly)."""
    case = rectangular_case(nx=1, ny=1, mode="tension")
    data = case.model_dump()
    data["name"] = "Exact membrane shear patch"
    data["constraints"] = [{"node": 0, "ux": True, "uy": True}, {"node": 1, "uy": True}]
    gamma = .001
    tau = case.material.young_modulus_pa/(2*(1+case.material.poisson_ratio))*gamma
    sigma = np.array([[0, tau], [tau, 0]])
    force = np.zeros((4, 2))
    for a, b in ((0, 1), (1, 3), (3, 2), (2, 0)):
        delta = np.asarray(case.nodes[b])-case.nodes[a]
        edge_force = case.thickness_m*(sigma @ [delta[1], -delta[0]])
        force[[a, b]] += edge_force/2
    data["loads"] = [{"node": i, "fx_n": f[0], "fy_n": f[1]} for i, f in enumerate(force)]
    return AnalysisCase.model_validate(data), gamma, tau


def checked_review(case, tmp_path, project=None):
    pytest.importorskip("solidspy")
    checked = check_mystran(case, tmp_path, mesh_project=project, include_elements=True)
    assert checked.report["passed"], str(checked.directory)
    assert checked.report["status"] == "element_check_passed"
    return read_run(checked.directory/checked.report["review_run_directory"])


def test_native_tension_cyclic_local_axes_and_exact_strain(tmp_path):
    case = rectangular_case(nx=3, ny=2, mode="tension", force_n=1000)
    case.triangles = [tri[1:] + tri[:1] for tri in case.triangles]
    run = checked_review(case, tmp_path)
    sigma = 1000/(.1*case.thickness_m)
    epsilon = sigma/case.material.young_modulus_pa
    np.testing.assert_allclose(run.result.element_stress_pa,
        np.tile([sigma, 0, 0], (len(case.triangles), 1)), rtol=2e-5, atol=2e-5*sigma)
    np.testing.assert_allclose(run.result.element_strain,
        np.tile([epsilon, -case.material.poisson_ratio*epsilon, 0], (len(case.triangles), 1)),
        rtol=2e-5, atol=2e-5*epsilon)


def test_native_pure_shear_patch_preserves_engineering_gamma(tmp_path):
    case, gamma, tau = pure_shear_case()
    run = checked_review(case, tmp_path)
    np.testing.assert_allclose(run.result.element_stress_pa, np.tile([0, 0, tau], (2, 1)),
                               rtol=2e-5, atol=2e-5*tau)
    np.testing.assert_allclose(run.result.element_strain, np.tile([0, 0, gamma], (2, 1)),
                               rtol=2e-5, atol=2e-5*gamma)
    np.testing.assert_allclose(run.result.element_von_mises_pa, np.sqrt(3)*tau, rtol=2e-5)


def test_native_cantilever_element_recovery(tmp_path):
    run = checked_review(rectangular_case(nx=4, ny=2), tmp_path)
    assert run.result.strain_energy_j > 0


def test_native_l_bracket_element_review_and_project(tmp_path):
    project = read_mesh_project(Path(__file__).resolve().parents[1]/"examples/l-bracket-mesh-project.json")
    run = checked_review(build_region_case(project), tmp_path, project)
    assert run.mesh_project == project
    assert run.result.backend == "mystran-experimental"
