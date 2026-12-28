"""Closed-wall filling, exact boundary replay and retained failure evidence."""
import copy
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from anvil import pressure_mesh as service
from anvil.cfd_transfer import _canonical, _digest
from anvil.solids import SolidMesh
from test_shared_surface_transfer import shared_case


def packet_and_mesh():
    packet, case = shared_case()
    packet.update(source_run_id='test-run', source_execution_sha256='a'*64)
    packet = json.loads(_canonical(packet))
    mesh = case.mesh.model_copy(deep=True)
    mesh.face_regions = {service.REGION: mesh.face_regions['skin']}
    return packet, mesh


def test_closed_boundary_volume_and_exact_shared_geometry():
    packet, mesh = packet_and_mesh()
    evidence = service._verify_mesh(packet, mesh)
    assert evidence['source_volume_m3'] == pytest.approx(1/6)
    assert evidence['relative_volume_error'] < 1e-14
    assert evidence['wall_triangles'] == 4
    packet['points_m'][0] = [1e-5,0,0]
    with pytest.raises(ValueError, match='identical'): service._verify_mesh(packet, mesh)


@pytest.mark.parametrize('kind', ['open', 'inside_out', 'disconnected', 'degenerate'])
def test_unfillable_wall_rejected(kind):
    packet, _ = packet_and_mesh()
    if kind == 'open': packet['triangles'].pop()
    if kind == 'inside_out': packet['triangles'] = [t[::-1] for t in packet['triangles']]
    if kind == 'degenerate': packet['points_m'][1] = packet['points_m'][0]
    if kind == 'disconnected':
        packet['points_m'] += (np.array(packet['points_m'])+[3,0,0]).tolist()
        packet['triangles'] += [[i+4 for i in t] for t in packet['triangles']]
    with pytest.raises(ValueError): service.boundary_volume(packet)


@pytest.mark.parametrize('kwargs', [dict(mesh_size_m=0),dict(mesh_size_m=float('nan')),
    dict(fixture_min_m=[0,0,0]),dict(fixture_min_m=[1,0,0],fixture_max_m=[0,1,1])])
def test_invalid_preparation_settings(kwargs):
    with pytest.raises(ValueError): service.PressureMeshRequest(**kwargs)


def test_explicit_node_selection_never_implies_restraints():
    _, mesh = packet_and_mesh()
    request = service.PressureMeshRequest(fixture_min_m=(-.1,-.1,-.1),fixture_max_m=(.6,.6,.01))
    groups = service.node_selections(mesh, request)
    assert set(groups['User fixture']) == {0,4,5,6}
    assert groups['xmax'] == [1]
    with pytest.raises(ValueError, match='3 to'):
        service.node_selections(mesh, service.PressureMeshRequest(fixture_min_m=(2,2,2),fixture_max_m=(3,3,3)))


def test_replay_checks_mesh_and_pressure_not_just_receipts(tmp_path, monkeypatch):
    import hashlib
    import whisper.pressure_exchange as exchange
    packet, mesh = packet_and_mesh()
    request = service.PressureMeshRequest()
    checks = service._verify_mesh(packet, mesh)
    mesh.provenance.update(boundary_verification=checks, imported_node_sets=service.node_selections(mesh, request),
        pressure_mesh_request=request.model_dump(mode='json'),
        gmsh_version='4.15.2', displacement_verification=service.PRECISION, structural_model=service.MODEL,
        pressure_sha256=_digest(packet), shared_surface_sha256=_digest(dict(points_m=packet['points_m'], triangles=packet['triangles'])),
        source_run_id=packet['source_run_id'],source_execution_sha256=packet['source_execution_sha256'])
    raw = mesh.model_dump_json().encode()
    state = dict(format='anvil-pressure-mesh',schema_version=1,status='verified',passed=True,checks=checks,
        pressure_sha256=_digest(packet),request_sha256=_digest(request.model_dump(mode='json')),mesh_sha256=hashlib.sha256(raw).hexdigest())
    for name, content in [('pressure-mesh.json',_canonical(state)), ('request.json',request.model_dump_json().encode()),
                          ('pressure.json',_canonical(packet)),('mesh.json',raw)]: (tmp_path/name).write_bytes(content)
    monkeypatch.setattr(exchange,'inspect_pressure',lambda *a,**k: copy.deepcopy(packet))
    assert service.read_pressure_mesh(tmp_path)['mesh'] == mesh
    mesh.provenance['imported_node_sets']['xmax'] = [0]
    raw = mesh.model_dump_json().encode(); (tmp_path/'mesh.json').write_bytes(raw)
    state['mesh_sha256'] = hashlib.sha256(raw).hexdigest(); (tmp_path/'pressure-mesh.json').write_bytes(_canonical(state))
    with pytest.raises(ValueError,match='does not replay'): service.read_pressure_mesh(tmp_path)


def test_native_failure_retains_captured_pressure_and_refuses_replay(tmp_path, monkeypatch):
    import whisper.pressure_exchange as exchange
    packet, _ = packet_and_mesh()
    monkeypatch.setattr(exchange,'export_pressure',lambda *a,**k: packet)
    def failed(*a,**k): raise RuntimeError('native failed')
    monkeypatch.setattr(service,'_execute',failed)
    with pytest.raises(service.NativeCheckError) as exc:
        service.mesh_pressure_boundary(tmp_path/'source',tmp_path/'runs')
    folder = exc.value.directory
    assert json.loads((folder/'pressure.json').read_bytes()) == packet
    assert json.loads((folder/'pressure-mesh.json').read_bytes())['passed'] is False
    with pytest.raises(ValueError,match='did not complete'): service.read_pressure_mesh(folder)


@pytest.mark.skipif(os.environ.get('ANVIL_GMSH_TEST') != '1',reason='Enable native Gmsh meshing')
def test_native_closed_tetrahedron_keeps_all_wall_facets(tmp_path):
    pytest.importorskip('gmsh')
    packet, _ = packet_and_mesh()
    (tmp_path/'request.json').write_text(service.PressureMeshRequest(mesh_size_m=.5).model_dump_json())
    (tmp_path/'pressure.json').write_bytes(_canonical(packet))
    run = subprocess.run([sys.executable,'-m','anvil.pressure_mesh',str(tmp_path)],capture_output=True,text=True,timeout=60)
    assert run.returncode == 0, run.stdout+run.stderr
    mesh = SolidMesh.model_validate_json((tmp_path/'mesh.json').read_bytes())
    assert service._verify_mesh(packet,mesh)['relative_volume_error'] < 1e-10


def test_qt_pressure_mesh_lifecycle(tmp_path):
    pytest.importorskip('PySide6');pytest.importorskip('pyvistaqt')
    run=subprocess.run([sys.executable,str(Path(__file__).with_name('qt_pressure_mesh_acceptance.py')),str(tmp_path)],
        capture_output=True,text=True,timeout=90,
        env=dict(os.environ,QT_QPA_PLATFORM='windows' if sys.platform=='win32' else 'offscreen'))
    assert run.returncode==0,run.stdout+run.stderr
    assert (tmp_path/'pressure-mesh-ui-passed.txt').read_text()=='passed'
