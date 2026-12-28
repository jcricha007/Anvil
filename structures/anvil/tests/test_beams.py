"""Independent traditional frame FEM comparison, beam contracts and deck audit."""
import hashlib
import json

import numpy as np
import pytest
from pydantic import ValidationError

from anvil.beams import BeamCantilever, beam_reference
from anvil.cli import main
from anvil.io import case_digest
from anvil.mystran_beams import compare_beam_nodal, export_beam, render_beam_deck


@pytest.mark.parametrize('shear', [0, 5/6])
@pytest.mark.parametrize('angle', [0, 37, -90])
def test_closed_form_against_assembled_traditional_frame_fem(shear, angle):
    b = BeamCantilever(elements=5, axial_force_n=700, transverse_force_n=-90, end_moment_nm=12,
                       shear_factor=shear, angle_deg=angle)
    E, A, I = b.young_modulus_pa, b.section.area_m2, b.section.bending_inertia_m4
    length = b.length_m/b.elements
    phi = 12*E*I/(shear*(E/(2*(1+b.poisson_ratio)))*A*length**2) if shear else 0
    # Standard 2-node frame element: axial linear and cubic beam bending,
    # with the conventional shear-flexible phi correction when requested.
    bending = E*I/(length**3*(1+phi))*np.array([
        [12, 6*length, -12, 6*length],
        [6*length, (4+phi)*length**2, -6*length, (2-phi)*length**2],
        [-12, -6*length, 12, -6*length],
        [6*length, (2-phi)*length**2, -6*length, (4+phi)*length**2]])
    ke = np.zeros((6, 6))
    ke[np.ix_([0, 3], [0, 3])] = E*A/length*np.array([[1, -1], [-1, 1]])
    ke[np.ix_([1, 2, 4, 5], [1, 2, 4, 5])] = bending
    matrix = np.zeros((3*(b.elements+1),)*2)
    for element in range(b.elements):
        indices = np.arange(element*3, element*3+6)
        matrix[np.ix_(indices, indices)] += ke
    force = np.zeros(len(matrix)); force[-3:] = [b.axial_force_n, b.transverse_force_n, b.end_moment_nm]
    displacement = np.zeros_like(force)
    displacement[3:] = np.linalg.solve(matrix[3:, 3:], force[3:])
    reaction = matrix@displacement-force
    ref = beam_reference(b)
    native = np.asarray(ref['displacement_6dof'])
    local = np.column_stack((native[:, :2]@b.basis().T, native[:, 5]))
    np.testing.assert_allclose(local, displacement.reshape(-1, 3), rtol=2e-11, atol=1e-15)
    assert ref['strain_energy_j'] == pytest.approx(.5*displacement@matrix@displacement, rel=2e-11)
    np.testing.assert_allclose(reaction[:3], [-700, 90, 78], rtol=1e-10, atol=1e-10)


def test_section_properties_and_known_tip_load():
    b = BeamCantilever(young_modulus_pa=200e9, transverse_force_n=-100)
    ref = beam_reference(b)
    assert b.section.area_m2 == pytest.approx(.0008)
    assert b.section.bending_inertia_m4 == pytest.approx(1.0666666666666668e-7)
    assert ref['displacement_6dof'][-1][1] == pytest.approx(-.0015625)
    assert ref['displacement_6dof'][-1][5] == pytest.approx(-.00234375)
    assert ref['strain_energy_j'] == pytest.approx(.078125)
    assert ref['spc_force_6dof'][0] == [0, 100, 0, 0, 0, 100]


@pytest.mark.parametrize('change', [{'kind': 'frame'}, {'units': 'inch'}, {'schema_version': '2.0'},
    {'elements': 1}, {'elements': 201}, {'elements': True}, {'length_m': 0},
    {'young_modulus_pa': float('inf')}, {'shear_factor': .001}, {'angle_deg': 181},
    {'transverse_force_n': 0}, {'transverse_force_n': -1e8}, {'transverse_force_n': 1e-100},
    {'section': {'height_m': -1}}, {'section': {'height_m': 1e-5, 'width_m': 1e-5}}])
def test_invalid_beam_request(change):
    with pytest.raises(ValidationError):
        BeamCantilever(**change)


def logical_cards(deck):
    lines = deck.splitlines(); start = lines.index('BEGIN BULK')+1; cards = []
    i = start
    while lines[i] != 'ENDDATA':
        line = lines[i]; name = line[:8].strip(); assert name.endswith('*')
        fields = []
        while True:
            assert len(line) == 80
            fields.extend(line[j:j+16].strip() for j in range(8, 72, 16))
            label = line[72:80].strip(); i += 1
            if not label:
                break
            line = lines[i]
            assert line[:8].strip() == label
        cards.append((name[:-1], fields))
    return cards


def test_beam_deck_and_export_are_input_only(tmp_path):
    b = BeamCantilever(angle_deg=37, axial_force_n=700, end_moment_nm=12, shear_factor=5/6)
    deck = render_beam_deck(b)
    assert deck == render_beam_deck(b)
    cards = logical_cards(deck)
    assert len([c for c in cards if c[0] == 'CBAR']) == b.elements
    grids = [v for name, v in cards if name == 'GRID']
    np.testing.assert_allclose([[float(v[2]), float(v[3])] for v in grids], b.nodes_m(), rtol=1e-9)
    bars = [v for name, v in cards if name == 'CBAR']
    np.testing.assert_allclose([float(v) for v in bars[0][4:7]], [*b.basis()[1], 0], rtol=1e-9)
    fields = next(v for name, v in cards if name == 'PBAR')
    assert float(fields[2]) == pytest.approx(b.section.area_m2)
    assert float(fields[3]) == pytest.approx(b.section.bending_inertia_m4)
    assert float(fields[4]) == pytest.approx(b.section.out_of_plane_inertia_m4)
    assert float(fields[5]) == 0
    assert [float(v) for v in fields[16:19]] == pytest.approx([5/6, 5/6, 0])
    supports = [v for name, v in cards if name == 'SPC']
    assert supports[0][2] == '123456'
    assert all(v[2] == '345' for v in supports[1:])
    forces = [v for name, v in cards if name == 'FORCE']
    total = sum(float(v[3])*np.array([float(f) for f in v[4:7]]) for v in forces)
    np.testing.assert_allclose(total[:2], np.array([700, -100])@b.basis(), rtol=1e-9)
    assert next(v for name, v in cards if name == 'MOMENT')[3] == '12.'
    directory = export_beam(b, tmp_path)
    manifest = json.loads((directory/'manifest.json').read_text(encoding='utf-8'))
    assert not manifest['native_solver_executed']
    assert manifest['beam_sha256'] == case_digest(b)
    for name, digest in manifest['files'].items():
        assert hashlib.sha256((directory/name).read_bytes()).hexdigest() == digest
    assert export_beam(b, tmp_path) != directory


def printed_reference(b):
    ref = beam_reference(b)
    return {k: [[float(f'{v:.6E}') for v in row] for row in ref[k]] for k in ('displacement_6dof', 'spc_force_6dof')}


@pytest.mark.parametrize('angle', [0, 37, -90, 180])
def test_rounded_nodal_comparison_including_zero_local_channel(angle):
    b = BeamCantilever(angle_deg=angle)
    checks, work = compare_beam_nodal(b, printed_reference(b))
    assert max(checks.values()) < 1e-5
    assert work > 0


@pytest.mark.parametrize('key,node,dof', [('displacement_6dof', 4, 1), ('displacement_6dof', 2, 5),
    ('spc_force_6dof', 0, 5), ('spc_force_6dof', 2, 1), ('displacement_6dof', 0, 1),
    ('displacement_6dof', 2, 2), ('displacement_6dof', 2, 4)])
def test_corrupted_native_values_fail(key, node, dof):
    b = BeamCantilever()
    data = printed_reference(b); data[key][node][dof] += .01
    checks, _ = compare_beam_nodal(b, data)
    assert max(checks.values()) > 1e-5


def test_beam_cli_reference_schema_and_export(tmp_path, capsys):
    b = BeamCantilever(); path = tmp_path/'beam.json'
    path.write_text(b.model_dump_json(), encoding='utf-8')
    assert main(['schema', 'beam']) == 0
    assert json.loads(capsys.readouterr().out)['properties']['kind']['const'] == 'beam_cantilever'
    assert main(['beam-reference', str(path)]) == 0
    assert json.loads(capsys.readouterr().out)['kind'] == 'closed_form_reference'
    assert main(['export-mystran-beam', str(path), '--output', str(tmp_path)]) == 0
    assert json.loads(capsys.readouterr().out)['native_solver_executed'] is False
