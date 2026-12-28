"""Real MYSTRAN solves through the service, with reference solving forbidden."""
import builtins
import os
from pathlib import Path

import numpy as np
import pytest

from anvil.archives import read_run
from anvil.backends.mystran import MystranBackend
from anvil.cases import rectangular_case
from anvil.io import export_run
from anvil.regions import build_region_case, read_mesh_project
from anvil.service import solve_case
from test_mystran_element_acceptance import pure_shear_case

pytestmark = pytest.mark.skipif(not os.environ.get('ANVIL_MYSTRAN_EXECUTABLE'),
    reason='Native backend acceptance requires ANVIL_MYSTRAN_EXECUTABLE')


@pytest.mark.parametrize('benchmark', ['tension', 'shear', 'cantilever', 'l-bracket', 'fine-cantilever'])
def test_native_backend_service_solve_and_reopen_without_solidspy(tmp_path, monkeypatch, benchmark):
    project = None
    if benchmark == 'l-bracket':
        project = read_mesh_project(Path(__file__).resolve().parents[1]/'examples/l-bracket-mesh-project.json')
        case = build_region_case(project)
    elif benchmark == 'shear':
        case, gamma, tau = pure_shear_case()
    elif benchmark == 'fine-cantilever':
        case = rectangular_case(nx=192, ny=48)
    else:
        case = rectangular_case(nx=3, ny=2, mode='tension' if benchmark == 'tension' else 'cantilever', force_n=1000)
        if benchmark == 'tension':
            case.triangles = [tri[1:] + tri[:1] for tri in case.triangles]
    original = builtins.__import__
    def guarded(name, *args, **kwargs):
        if name.split('.')[0] == 'solidspy':
            raise AssertionError('Native backend must run without SolidsPy')
        return original(name, *args, **kwargs)
    monkeypatch.setattr(builtins, '__import__', guarded)
    def forbidden(*args, **kwargs):
        raise AssertionError('Native solve must not run a reference solver')
    monkeypatch.setattr('anvil.mystran_native.solve_case', forbidden)
    result = solve_case(case, backend=MystranBackend(diagnostics_root=tmp_path/'diagnostics'))
    assert result.backend == 'mystran' and result.strain_energy_j > 0
    if benchmark == 'tension':
        sigma = 1000/(.1*case.thickness_m)
        eps = sigma/case.material.young_modulus_pa
        np.testing.assert_allclose(result.element_stress_pa, np.tile([sigma, 0, 0], (len(case.triangles), 1)),
                                   rtol=2e-5, atol=2e-5*sigma)
        np.testing.assert_allclose(result.element_strain, np.tile([eps, -case.material.poisson_ratio*eps, 0], (len(case.triangles), 1)),
                                   rtol=2e-5, atol=2e-5*eps)
    elif benchmark == 'shear':
        np.testing.assert_allclose(result.element_strain, np.tile([0, 0, gamma], (2, 1)), rtol=2e-5, atol=2e-5*gamma)
        np.testing.assert_allclose(result.element_von_mises_pa, np.sqrt(3)*tau, rtol=2e-5)
    folder = export_run(case, result, tmp_path/'runs', mesh_project=project)
    loaded = read_run(folder)
    assert loaded.result == result and loaded.mesh_project == project
