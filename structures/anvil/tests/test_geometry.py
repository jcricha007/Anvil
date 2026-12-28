"""Geometry contracts, isolation failures and CLI dispatch without native Gmsh."""
import hashlib
from importlib import metadata
import json
import subprocess
import sys

import pytest
from pydantic import ValidationError

from anvil import geometry
from anvil.cli import main
from anvil.models import CaseError, SolveError


@pytest.mark.parametrize('change', [
    {'schema_version': '2'}, {'shape': 'arbitrary_script'}, {'length_m': float('nan')},
    {'height_m': 1e308}, {'mesh_size_m': 1e-8}, {'mesh_size_m': .3},
    {'hole_radius_m': .1}, {'hole_center_x_m': .01}, {'hole_center_y_m': .001},
    {'shape': 'filleted_l_bracket', 'leg_width_m': .2},
    {'shape': 'filleted_l_bracket', 'fillet_radius_m': .13},
    {'shape': 'filleted_l_bracket', 'fillet_radius_m': 1e-6},
    {'script': 'arbitrary.geo'}, {'length_m': 100},
])
def test_invalid_recipe(change):
    with pytest.raises(ValidationError):
        geometry.GeometryRequest(**change)


def test_analytic_areas_and_setups():
    import math
    request = geometry.GeometryRequest()
    assert request.analytic_area_m2() == pytest.approx(.5*.2-math.pi*.035**2)
    bracket = geometry.GeometryRequest(shape='filleted_l_bracket')
    assert bracket.analytic_area_m2() == pytest.approx(.08*(.5+.2)-.08**2+.02**2*(1-math.pi/4))
    tension = geometry.geometry_setup('tension', 1000)
    assert tension.supports[0].ux and not tension.supports[0].uy
    assert tension.edge_forces[0].total_fx_n == 1000
    assert geometry.geometry_setup('cantilever', -100).edge_forces[0].total_fy_n == -100
    with pytest.raises(CaseError):
        geometry.geometry_setup('unknown', 1)
    with pytest.raises(ValidationError):
        geometry.geometry_setup('tension', float('inf'))


@pytest.mark.parametrize('version', [None, '4.14.0'])
def test_dependency_preflight_no_artifacts(tmp_path, monkeypatch, version):
    def installed(name):
        if version is None:
            raise metadata.PackageNotFoundError(name)
        return version
    monkeypatch.setattr(geometry.metadata, 'version', installed)
    with pytest.raises(CaseError):
        geometry.generate_geometry_mesh({}, tmp_path)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize('timeout', [0, -1, 601, float('nan'), float('inf')])
def test_timeout_preflight(tmp_path, timeout):
    with pytest.raises(CaseError):
        geometry.generate_geometry_mesh({}, tmp_path, timeout_s=timeout)
    assert list(tmp_path.iterdir()) == []


def test_worker_failure_retains_hashed_recipe_and_logs(tmp_path, monkeypatch):
    monkeypatch.setattr(geometry.metadata, 'version', lambda name: geometry.GMSH_VERSION)
    def broken(folder, timeout):
        (folder/'stderr.log').write_text('diagnostic failure', encoding='utf-8')
        raise SolveError('worker failed')
    monkeypatch.setattr(geometry, '_run_worker', broken)
    with pytest.raises(geometry.GeometryMeshError) as error:
        geometry.generate_geometry_mesh({}, tmp_path)
    folder = error.value.directory
    report = json.loads((folder/'meshing-report.json').read_text(encoding='utf-8'))
    assert report['status'] == 'failed'
    assert report['error'] == 'worker failed'
    for name, digest in report['files'].items():
        assert hashlib.sha256((folder/name).read_bytes()).hexdigest() == digest
    assert 'geometry.json' in report['files']
    assert not (folder/'mesh-project.json').exists()


@pytest.mark.parametrize('script,timeout,message', [
    ('raise SystemExit(7)', 5, 'status 7'),
    ('import time; time.sleep(10)', .1, 'timed out'),
    ("from pathlib import Path; Path('large').write_bytes(b'x'*2048)", 5, 'size limit'),
])
def test_child_process_limits(tmp_path, monkeypatch, script, timeout, message):
    real_popen = subprocess.Popen
    children = []
    def start(args, **kwargs):
        child = real_popen([sys.executable, '-c', script], **kwargs)
        children.append(child)
        return child
    monkeypatch.setattr(geometry.subprocess, 'Popen', start)
    monkeypatch.setattr(geometry, 'MAX_FILE_BYTES', 1024)
    with pytest.raises(SolveError, match=message):
        geometry._run_worker(tmp_path, timeout)
    assert children[0].poll() is not None


def test_geometry_cli_schema_and_error(tmp_path, capsys):
    assert main(['schema', 'geometry']) == 0
    assert json.loads(capsys.readouterr().out)['properties']['shape']['enum'] == ['plate_hole', 'filleted_l_bracket']
    recipe = tmp_path/'bad.json'
    recipe.write_text('{"shape":"script"}', encoding='utf-8')
    assert main(['mesh-geometry', str(recipe), '--output', str(tmp_path/'runs')]) == 2
    assert not (tmp_path/'runs').exists()
