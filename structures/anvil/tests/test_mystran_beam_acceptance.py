"""Real CBAR execution against traditional beam formulas; opt in via executable."""
import json
import os

import pytest

from anvil.beams import BeamCantilever
from anvil.mystran_beams import check_mystran_beam

pytestmark = pytest.mark.skipif(not os.environ.get('ANVIL_MYSTRAN_EXECUTABLE'),
    reason='Native CBAR acceptance requires ANVIL_MYSTRAN_EXECUTABLE')


@pytest.mark.parametrize('changes', [
    {'transverse_force_n': 0, 'axial_force_n': 1000},
    {'transverse_force_n': -100},
    {'transverse_force_n': 0, 'end_moment_nm': 20},
    {'angle_deg': 37, 'axial_force_n': 700, 'transverse_force_n': -90, 'end_moment_nm': 12},
    {'length_m': .2, 'shear_factor': 5/6, 'transverse_force_n': -1000},
    {'angle_deg': -90, 'shear_factor': 5/6, 'transverse_force_n': 100},
])
def test_native_cbar_cantilever(tmp_path, changes, monkeypatch):
    b = BeamCantilever(**changes)
    checked = check_mystran_beam(b, tmp_path)
    assert checked.report['passed'], json.dumps(checked.report, indent=2)
    assert checked.report['native_solver_executed'] and checked.report['native_solver_completed']
    assert checked.report['status'] == 'beam_check_passed'
    assert checked.report['external_work_energy_j'] > 0
    assert (checked.directory/'native'/'model.bdf').exists()
    assert (checked.directory/'native-nodal.json').exists()

    from anvil.beam_archives import read_beam_run, export_beam_run, export_beam_csv
    def forbidden(*args, **kwargs):
        raise AssertionError('Reopening native results must not rerun MYSTRAN')
    monkeypatch.setattr('anvil.mystran_native._execute', forbidden)
    loaded = read_beam_run(checked.directory)
    copied = export_beam_run(loaded, tmp_path/'portable')
    assert read_beam_run(copied).nodal == loaded.nodal
    assert export_beam_csv(copied, tmp_path/'nodes.csv').is_file()
