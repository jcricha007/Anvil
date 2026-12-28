"""Opt-in acceptance using the actual pinned native Gmsh worker and SolidsPy."""
import hashlib
import json
import os
from pathlib import Path

import numpy as np
import pytest

from anvil import read_run, solve_case
from anvil.cli import main
from anvil.geometry import GeometryRequest, geometry_setup, validate_geometry_mesh
from anvil.io import export_run
from anvil.models import SolveError
from anvil.regions import build_region_case, read_mesh_project

pytestmark = pytest.mark.skipif(os.environ.get('ANVIL_GMSH_TEST') != '1', reason='Set ANVIL_GMSH_TEST=1 with gmsh extra installed for native acceptance')


@pytest.mark.parametrize('shape,preset,force', [('plate_hole', 'tension', 1000), ('filleted_l_bracket', 'cantilever', -100)])
def test_native_geometry_to_solve_and_archive(tmp_path, capsys, shape, preset, force):
    request = GeometryRequest(shape=shape, setup=geometry_setup(preset, force))
    recipe = tmp_path/'geometry.json'
    recipe.write_text(request.model_dump_json(), encoding='utf-8')
    assert main(['mesh-geometry', str(recipe), '--output', str(tmp_path/'meshes')]) == 0
    payload = json.loads(capsys.readouterr().out)
    project = read_mesh_project(payload['project'])
    folder = Path(payload['meshing_directory'])
    report = json.loads((folder/'meshing-report.json').read_text(encoding='utf-8'))
    assert report['runtime'] == {'gmsh_version': '4.15.2', 'api_version': '4.15.2'}
    assert report['checks']['area_relative_difference'] < .001
    for name, digest in report['files'].items():
        assert hashlib.sha256((folder/name).read_bytes()).hexdigest() == digest
    assert project.setup == request.setup
    case = build_region_case(project)
    total = np.sum([[load.fx_n, load.fy_n] for load in case.loads], axis=0)
    assert total == pytest.approx([force, 0] if preset == 'tension' else [0, force], abs=1e-10)
    result = solve_case(case)
    assert result.force_balance_relative < 1e-8
    assert result.moment_balance_relative < 1e-8
    assert result.free_residual_relative < 1e-8
    # Independent standard linear FEM identity U = 1/2 u^T f.
    work = sum(np.dot(result.displacement_m[load.node], [load.fx_n, load.fy_n]) for load in case.loads)/2
    assert work > 0
    assert result.strain_energy_j == pytest.approx(work, rel=1e-8)
    doubled = case.model_dump()
    for load in doubled['loads']:
        load['fx_n'] *= 2
        load['fy_n'] *= 2
    result2 = solve_case(doubled)
    np.testing.assert_allclose(result2.displacement_m, 2*np.asarray(result.displacement_m), rtol=1e-10, atol=1e-15)
    assert result2.strain_energy_j == pytest.approx(4*result.strain_energy_j, rel=1e-10)
    loaded = read_run(export_run(case, result, tmp_path/'runs', mesh_project=project))
    assert loaded.mesh_project == project
    assert loaded.result.case_sha256 == result.case_sha256
    altered = project.mesh.model_copy(deep=True)
    altered.edge_regions.pop('hole' if shape == 'plate_hole' else 'fillet')
    with pytest.raises(SolveError, match='physical groups'):
        validate_geometry_mesh(request, altered)
