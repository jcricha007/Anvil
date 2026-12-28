"""Real optional native tests. Set ANVIL_MYSTRAN_EXECUTABLE to MYSTRAN 19.0.0.

These tests never substitute a mock process for a missing native executable.
"""

import os
from pathlib import Path

import numpy as np
import pytest

from anvil.cases import rectangular_case
from anvil.models import AnalysisCase
from anvil.mystran_native import check_mystran
from anvil.regions import build_region_case, read_mesh_project

pytestmark = pytest.mark.skipif(not os.environ.get("ANVIL_MYSTRAN_EXECUTABLE"),
    reason="Native MYSTRAN acceptance requires ANVIL_MYSTRAN_EXECUTABLE")


def test_native_exact_tension_patch_and_support_loads(tmp_path):
    pytest.importorskip("solidspy")
    case = rectangular_case(nx=3, ny=2, mode="tension", force_n=1000)
    data = case.model_dump()
    data["loads"].append({"node": 0, "fx_n": 55, "fy_n": -13})
    case = AnalysisCase.model_validate(data)
    checked = check_mystran(case, tmp_path)
    assert checked.report["passed"], str(checked.directory)
    import json
    native = json.loads((checked.directory/"native-nodal.json").read_text(encoding="utf-8"))
    strain = 1000/(.1*case.thickness_m*case.material.young_modulus_pa)
    exact = np.asarray(case.nodes)*[strain, -case.material.poisson_ratio*strain]
    np.testing.assert_allclose(np.asarray(native["displacement_6dof"])[:, :2], exact, rtol=2e-6, atol=1e-13)
    np.testing.assert_allclose(np.asarray(native["spc_force_6dof"])[:, :2].sum(axis=0), [-1055, 13], atol=2e-3)


def test_native_cantilever_nodal_reaction_work_and_equilibrium(tmp_path):
    pytest.importorskip("solidspy")
    case = rectangular_case(nx=4, ny=2, mode="cantilever", force_n=-100)
    checked = check_mystran(case, tmp_path)
    assert checked.report["passed"], str(checked.directory)
    assert checked.report["external_work_energy_j"] > 0


def test_native_imported_l_bracket_project(tmp_path):
    pytest.importorskip("solidspy")
    project = read_mesh_project(Path(__file__).resolve().parents[1]/"examples/l-bracket-mesh-project.json")
    checked = check_mystran(build_region_case(project), tmp_path, mesh_project=project)
    assert checked.report["passed"], str(checked.directory)
