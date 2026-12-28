from copy import deepcopy
import pytest

from anvil.composite_laminate_archives import save_laminate_run
from anvil.coreweave_review import review
from anvil.strength_sources import read_strength_source
from anvil.strength_archives import save_strength_run
from test_strength_assessment import authored
from test_coreweave_review import skin


def assess(skin, root):
    folder = save_laminate_run(skin, root/'runs')
    source = read_strength_source('laminate_section', folder)
    card = authored(source, factor=2)
    return review(save_strength_run(card, folder, root/'strength'))


def test_face_envelope(skin, tmp_path):
    from oxcart_coreweave.anvil_review import envelope, table_data
    skin.membrane_n_per_m = (0,0,0)
    skin.moment_n = (1,0,0)
    a = assess(skin, tmp_path)
    skin.moment_n = (-2,0,0)
    b = assess(skin, tmp_path)
    assert a['rows'][0]['criterion'] == 'compression_1'
    assert b['rows'][0]['criterion'] == 'tension_1'
    assert a['rows'][0]['utilization'] == pytest.approx(abs(a['rows'][0]['stress_pa'][0])*2/1e8)
    rows = envelope([a,b], b)
    assert len(rows) == 16 and all(r['case'] == b['case_id'] for r in rows)
    assert table_data(b)[0][-1] == 'Margin'
    newer = dict(b, assessment=None, load_revision='updated')
    assert all(r['case'] == a['case_id'] for r in envelope([a,b,newer],a))
    assert all(r['factor'] == 2 for r in rows)
    different = deepcopy(a)
    different['assessment']['basis'] = 'different'
    assert all(r['case'] == a['case_id'] for r in envelope([a,different],a))
    assert envelope([a,b],dict(b, variant=True)) == []


def test_zero_demand(skin, tmp_path):
    skin.membrane_n_per_m = skin.moment_n = (0,0,0)
    result = assess(skin, tmp_path)
    assert all(r['margin'] is None and r['reserve'] is None for r in result['rows'])
