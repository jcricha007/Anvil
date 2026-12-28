import os
import shutil

import numpy as np
import pytest

from anvil.coreweave_coupon import Setup
from anvil.coreweave_coupon_native import solve
from anvil.coreweave_review import review
from anvil.layered_composite_native import read_layered_composite_run
from anvil.strength_sources import read_strength_source
from anvil.strength_archives import save_strength_run
from test_coreweave_coupon import SETUP, panel
from test_strength_assessment import authored

CCX = os.environ.get('ANVIL_CALCULIX_EXECUTABLE')
pytestmark = pytest.mark.skipif(not CCX, reason='Needs CalculiX 2.23')


def test_coupon_strength_and_relocation(panel, tmp_path):
    from oxcart_coreweave.anvil_review import table_data
    folder = solve(panel(False), 'Skin', Setup(**dict(SETUP, representative=True)), tmp_path, CCX)
    moved = tmp_path/'relocated'
    shutil.copytree(folder, moved)
    record = review(moved)
    assert record == review(folder)
    assert len(record['rows']) == 8 and 'IP' in table_data(record)[0]
    source = read_strength_source('layered_composite', moved)
    assessment = save_strength_run(authored(source), moved, tmp_path/'assess')
    assessed = review(assessment)
    assert max(r['utilization'] for r in assessed['rows']) == pytest.approx(abs(source.stress).max()/1e8)
    assert 'IP' in table_data(assessed)[0][2]
    (moved/'panel.cwgeom').write_bytes(panel())
    with pytest.raises(ValueError, match='reproduce'):
        review(moved)


def test_thin_axial_refinement(panel, tmp_path):
    raw = panel(axial=True)
    observed = []
    for nx in (4,8):
        setup = Setup(**dict(SETUP, nx=nx, ny=nx//2))
        run = read_layered_composite_run(solve(raw, 'Skin', setup, tmp_path, CCX))
        result = run['result']
        assert result['passed']
        stress = np.asarray(result['ip_stress_local_pa'])[:,:,0]
        # Middle half of the axial panel, outside clamp and load faces.
        center = np.arange(len(stress)) % nx
        field = stress[(center >= nx//4) & (center < 3*nx//4)]
        expected = 10/(.0254*.001)
        assert field.mean() == pytest.approx(expected, rel=.005)
        assert result['checks']['force_balance_relative'] < 1e-4
        assert result['checks']['energy_work_relative'] < 1e-4
        observed.append(result['strain_energy_j'])
    assert observed[0] == pytest.approx(observed[1], rel=.02)
