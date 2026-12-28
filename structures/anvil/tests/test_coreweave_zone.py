"""Import a retained planar stack without deriving loads or editing its source."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import sys

import numpy as np
import pytest

from anvil.composite_laminates import analyze_laminate, request_digest, LaminateRequest
from anvil.composite_laminate_archives import read_laminate_run, save_laminate_run
from anvil.composite_laminate_documents import request_from_document, validate_laminate_document
from anvil.composite_laminate_zones import scheduled_zones, zone_draft
from anvil.tool_documents import validate_tool_documents


ROOT = Path(__file__).resolve().parents[3] / 'software/coreweave'


@pytest.fixture
def project(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT))
    from oxcart_coreweave.geometry_project import GeometryProject
    from oxcart_coreweave.mesh_preview import read_stl_preview
    from oxcart_coreweave.fiber_frame import make_frame
    preview = read_stl_preview(ROOT/'examples/geometry_smoke_panel.stl', units='in')
    card = dict(id='UD', revision='1', source='Test fixture', density_kg_m3=1600,
                e1_pa=135e9, e2_pa=10e9, g12_pa=5e9, nu12=.3)
    plies = [dict(material=card, angle_deg=27, thickness_mm=.25),
             dict(material=dict(card, revision='2', e1_pa=110e9), angle_deg=-40, thickness_mm=.125)]
    stack = dict(plies=plies, core=None)
    return GeometryProject(preview, {1: 'Skin', 2: 'Tab'}, {'Skin': stack, 'Tab': deepcopy(stack)},
                           frames={'Skin': make_frame([preview.faces[0]], [0, 1, 0])})


def encoded(project):
    from oxcart_coreweave.geometry_project import encode_project
    return encode_project(project)


def loaded(project):
    draft = zone_draft(encoded(project), 'Skin')
    draft['loads'] = ['1000', '-20', '310', '0', '-1', '.25']
    return request_from_document(draft)


def test_zone_to_archive_without_coreweave(project, tmp_path, monkeypatch):
    raw = encoded(project)
    assert scheduled_zones(raw) == ['Skin', 'Tab']
    draft = zone_draft(raw, 'Skin')
    assert validate_tool_documents({'laminate': draft})['laminate'] == draft
    assert draft['loads'] == ['']*6
    with pytest.raises(ValueError, match='six'):
        request_from_document(draft)
    request = loaded(project)
    section = request.origin.section
    assert section.faces == [1] and section.x == (0, 1, 0)
    assert section.area_m2 == pytest.approx(.0508*.0254/2)
    assert section.project_sha256 == sha256(raw).hexdigest()
    assert section.schedule_revision == project.schedule_revision('Skin')
    assert [p.ply_id for p in section.plies] == project.identities['Skin']['plies']
    assert [p.angle_deg for p in request.plies] == [27, -40]
    assert request.materials['m2'].e1_pa == 110e9
    assert request.moment_n == (0, -1, .25)
    assert request.membrane_n_per_m == (1000, -20, 310)
    old = request_digest(request)
    folder = save_laminate_run(request, tmp_path)
    request.plies[0].angle_deg = 90
    assert request_digest(request) != old and request.origin.section.plies[0].angle_deg == 27
    for key in list(sys.modules):
        if key.startswith('oxcart_coreweave'):
            monkeypatch.setitem(sys.modules, key, None)
    replay = read_laminate_run(folder)
    assert replay['result']['passed']
    assert replay['result']['areal_mass_kg_m2'] == pytest.approx(.6)
    assert replay['result']['thickness_m'] == pytest.approx(.000375)
    assert replay['result']['request_sha256'] == old


def test_reverse_asymmetric_and_rotate_local_loads(project):
    from oxcart_coreweave.fiber_frame import make_frame
    a = analyze_laminate(loaded(project))
    project.frames['Skin'] = make_frame([project.preview.faces[0]], [1, 0, 0])
    b = analyze_laminate(loaded(project))
    np.testing.assert_allclose(a['midplane_strain'], b['midplane_strain'])
    project.layups['Skin']['plies'].reverse()
    project.identities['Skin']['plies'].reverse()
    c = analyze_laminate(loaded(project))
    np.testing.assert_allclose(b['b_n'], -np.asarray(c['b_n']), atol=1e-10)
    assert np.max(np.abs(c['b_n'])) > 1


def test_zone_refusals_and_origin_integrity(project):
    raw = encoded(project)
    with pytest.raises(ValueError, match='frame'):
        zone_draft(raw, 'Tab')
    with pytest.raises(ValueError, match='scheduled'):
        zone_draft(raw, 'Absent')
    draft = zone_draft(raw, 'Skin')
    draft['origin']['section']['plies'][0]['angle_deg'] = 5
    with pytest.raises(ValueError, match='identity'):
        validate_laminate_document(draft)
    payload = loaded(project).model_dump(mode='json')
    del payload['moment_n']
    with pytest.raises(ValueError, match='six'):
        LaminateRequest.model_validate(payload)
    stack = project.layups['Skin']
    material = dict(id='core', revision='1', source='fixture', density_kg_m3=55)
    stack['core'] = dict(after_ply=1, thickness_mm=3, material=material)
    with pytest.raises(ValueError, match='sandwich'):
        loaded(project)
    stack['core'] = None
    stack['plies'][1]['material'] = material
    with pytest.raises(ValueError, match='Density'):
        loaded(project)


def test_example_and_foundry_end_to_end(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from unittest.mock import Mock
    monkeypatch.syspath_prepend(str(ROOT))
    monkeypatch.syspath_prepend(str(ROOT.parent/'skyfall'))
    from skyfall.foundry import Card, ProjectMaterials, PROPERTIES
    from skyfall.solver_material import apply_packet
    from oxcart_coreweave.geometry_project import decode_project
    from oxcart_coreweave.geometry_workbench import GeometryWorkbench

    project = decode_project((ROOT/'examples/planar_skin.cwgeom').read_bytes())
    source = (ROOT/'examples/geometry_smoke_panel.stl').read_bytes().replace(b'\r\n', b'\n')
    assert project.preview.sha256 == sha256(source).hexdigest()
    assert analyze_laminate(loaded(project))['areal_mass_kg_m2'] == pytest.approx(1.6)
    values = dict(density=1550, longitudinal_modulus=120e9, transverse_modulus=9e9,
                  in_plane_shear_modulus=5e9, nu12=.28)
    properties = {k: dict(value=v, unit=PROPERTIES[k][1], basis='reported_reference',
                          conditions='Fixture only', source=dict(reference='Test', locator='Coupon', revision='1'))
                  for k, v in values.items()}
    card = Card.from_document(dict(id='test-ud', family='composite', label='Test', revision=1,
                                   grade='Test', form='Test', condition='Test', properties=properties))
    pins = ProjectMaterials()
    ids = project.identities['Skin']
    for key in ids['plies']:
        pins = pins.pin('COREWEAVE', key, card)
        pins = pins.set_solver(next(u for u in pins.uses if u.location == key), True,
                               solver='coreweave.section', destination=ids['zone']+'/'+key)
    app = SimpleNamespace(**vars(project), update_layup_summary=Mock(), notice=Mock())
    app.assign_layer_materials = lambda layers: GeometryWorkbench.assign_layer_materials(app, layers)
    apply_packet(app, 'COREWEAVE', pins.solver_packet('COREWEAVE'))
    model = loaded(project)
    assert model.materials['m1'].e1_pa == 120e9 and card.ref.digest in model.materials['m1'].source
    result = read_laminate_run(save_laminate_run(model, tmp_path))['result']
    assert result['areal_mass_kg_m2'] == pytest.approx(1.55)


def test_real_qt_import_cancel_calculate_and_reopen(project, tmp_path):
    import os
    import subprocess
    pytest.importorskip('PySide6')
    path = tmp_path/'source.cwgeom'
    path.write_bytes(encoded(project))
    helper = Path(__file__).with_name('qt_coreweave_zone.py')
    env = dict(os.environ, QT_QPA_PLATFORM='windows' if sys.platform == 'win32' else 'offscreen')
    env['PYTHONPATH'] = os.pathsep.join([str(ROOT), str(ROOT.parents[1]/'structures/anvil/src'),
                                         env.get('PYTHONPATH', '')])
    run = subprocess.run([sys.executable, str(helper), str(path)], env=env,
                         capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stdout + run.stderr
    assert path.read_bytes() == encoded(project)
