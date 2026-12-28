from pathlib import Path
import numpy as np
import pytest
from anvil.coreweave_coupon import preflight, estimate, Setup

SETUP = dict(representative=False, length_m=.0508, width_m=.0254, nx=4, ny=2,
             through=1, tip_force_n=(10,0,0), top_pressure_pa=0)


@pytest.fixture
def panel(monkeypatch):
    root = Path(__file__).resolve().parents[3]/'software/coreweave'
    monkeypatch.syspath_prepend(str(root))
    from oxcart_coreweave.geometry_project import decode_project, encode_project

    def make(rectangle=True, solid=True, axial=False, reverse=False):
        project = decode_project((root/'examples/planar_skin.cwgeom').read_bytes())
        if reverse:
            project.frames['Skin'].update(y=[0,-1,0], z=[0,0,-1])
        if rectangle:
            project.zones[2] = 'Skin'
            for mapping in (project.identities, project.layups):
                del mapping['Tab']
        for ply in project.layups['Skin']['plies']:
            if solid:
                ply['material'].update(e3_pa=9e9, g13_pa=5e9, g23_pa=3e9, nu13=.25, nu23=.3,
                                       source='Synthetic test fixture')
            if axial:
                ply['angle_deg'] = 0.
        return encode_project(project)
    return make


def test_rectangular_transfer(panel):
    setup = Setup(**SETUP)
    case, section = preflight(panel(), 'Skin', setup)
    flipped, _ = preflight(panel(reverse=True), 'Skin', setup)
    assert flipped.axis_y == (0,-1,0)
    info = estimate(case, section, setup)
    assert info['elements'] == 64 and info['ownership'][-1]['last'] == 64
    assert info['ownership'][2]['ply_id'] == section.plies[2].ply_id
    assert case.materials['m1'].E3 == 9e9
    for p, saved in zip(case.plies, section.plies):
        angle = np.deg2rad(saved.angle_deg)
        np.testing.assert_allclose(p.axis_1, [np.cos(angle), np.sin(angle), 0], atol=1e-12)


def test_refusals_and_explicit_representative(panel):
    with pytest.raises(ValueError, match='coverage'):
        preflight(panel(False), 'Skin', SETUP)
    preflight(panel(False), 'Skin', dict(SETUP, representative=True))
    with pytest.raises(ValueError, match='3D'):
        preflight(panel(solid=False), 'Skin', SETUP)
    for overrides in [dict(nx=100,ny=40),dict(through=9),dict(tip_force_n=[0]*3)]:
        with pytest.raises(ValueError):
            preflight(panel(), 'Skin', dict(SETUP, **overrides))
