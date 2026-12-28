import copy
import numpy as np
import pytest
from test_curved_transfer import curved_case
from anvil.solids import FACES, SolidCase
from anvil.shared_surface_transfer import map_shared_pressure, OPTIONS


def shared_case():
    _, case = curved_case(0)
    packet = dict(format='whisper-pressure-surface', schema_version=1, units='SI', normal_convention='solid_outward',
                  points_m=case.mesh.nodes[:4], triangles=[list(f[:3]) for f in FACES],
                  absolute_pressure_pa=[101000,101200,101000,101000], reference_pressure_pa=100000.)
    return packet, case


def test_closed_linear_pressure_has_exact_divergence_theorem_resultant():
    packet, case = shared_case()
    original = case.model_dump(mode='json')
    loaded, audit = map_shared_pressure(packet, case, 'skin', OPTIONS)
    np.testing.assert_allclose(audit['target_force_n'], [-200/6,0,0], atol=1e-10)
    np.testing.assert_allclose(audit['target_moment_nm'], [0,-200/24,200/24], atol=1e-10)
    assert loaded.forces and original == case.model_dump(mode='json')
    assert audit['max_forward_distance_m'] == audit['max_reverse_distance_m'] == 0


def test_quadratic_virtual_work_and_uniform_pressure_mid_edge_loads():
    packet, case = shared_case()
    data = case.model_dump(mode='json'); data['mesh']['face_regions'] = {'skin': [(0,1)]}
    case = SolidCase.model_validate(data)
    packet.update(points_m=packet['points_m'][:3], triangles=[[0,2,1]], absolute_pressure_pa=[101000]*3)
    loaded, _ = map_shared_pressure(packet, case, 'skin', OPTIONS)
    forces = np.zeros((10,3))
    for f in loaded.forces: forces[f.node] = f.force_n
    np.testing.assert_allclose(forces[:3], 0, atol=1e-10)
    np.testing.assert_allclose(forces[[4,5,6],2], [1000/6]*3, atol=1e-10)
    # Exact work for virtual u_z=x^2: integral over unit right triangle is 1/12.
    assert forces[:,2] @ np.asarray(case.mesh.nodes)[:,0]**2 == pytest.approx(1000/12)


@pytest.mark.parametrize('kind', ['offset', 'curved', 'missing', 'normal', 'pressure', 'options'])
def test_shared_contract_rejects_incompatible_geometry_or_inputs(kind):
    packet, case = shared_case(); packet = copy.deepcopy(packet); options = dict(OPTIONS)
    if kind == 'offset': packet['points_m'][0] = (1e-6,0,0)
    if kind == 'curved': _, case = curved_case(.01)
    if kind == 'missing': packet['triangles'].pop()
    if kind == 'normal': packet['triangles'] = [row[::-1] for row in packet['triangles']]
    if kind == 'pressure': packet['absolute_pressure_pa'][0] = float('nan')
    if kind == 'options': options['max_distance_m'] = .1
    with pytest.raises(ValueError): map_shared_pressure(packet, case, 'skin', options)


def test_shared_transfer_cancellation():
    packet, case = shared_case()
    def cancel(): raise InterruptedError('cancel')
    with pytest.raises(InterruptedError): map_shared_pressure(packet, case, 'skin', OPTIONS, checkpoint=cancel)
