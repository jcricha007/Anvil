from pathlib import Path
import os
import numpy as np
import pytest
from anvil.coreweave_mapping import coverage, prepare, accept
from anvil.coreweave_review import review
from anvil.composite_laminate_zones import zone_draft
from anvil.composite_laminate_documents import request_from_document
from anvil.composite_laminate_archives import save_laminate_run
from anvil.airframe_shell_models import airframe_shell_case
from anvil.airframe_shell_native import solve_airframe_shell
from test_coreweave_review import skin


def test_coverage_overlap_and_gap():
    t = np.array([[[0,0],[1,0],[1,1]],[[0,0],[1,1],[0,1]]], float)
    q = np.array([[[0,0],[1,0],[1,1],[0,1]]], float)
    assert coverage(t, q) == pytest.approx(1)
    for a,b in ((t[:1],q), (t,q+.01), (t,np.repeat(q,2,axis=0)), (t[[0,0]],q)):
        with pytest.raises(ValueError):
            coverage(a,b)


@pytest.mark.skipif(not os.getenv('ANVIL_CALCULIX_EXECUTABLE'), reason='Needs CalculiX 2.23')
def test_native_mapping_and_load_edit(skin, tmp_path):
    from oxcart_coreweave.geometry_project import decode_project, encode_project
    root = Path(__file__).resolve().parents[3]
    project = decode_project((root/'software/coreweave/examples/planar_skin.cwgeom').read_bytes())
    project.zones[2] = 'Skin'
    for mapping in (project.identities, project.layups):
        del mapping['Tab']
    raw = encode_project(project)
    draft = zone_draft(raw, 'Skin')
    case = airframe_shell_case(configuration='curved_skin', length_m=.0508, width_m=.0254,
        radius_m=0, nx=1, ny=2, origin=(0,.0127,0), tip_force_n=(1,0,0))
    run = solve_airframe_shell(case, tmp_path, executable=os.environ['ANVIL_CALCULIX_EXECUTABLE'])
    data = prepare(raw, draft['origin'], run, 'skin')
    with pytest.raises(ValueError, match='changed'):
        prepare(raw+b' ', draft['origin'], run, 'skin')
    assert float(accept(draft, data, 0)['loads'][0]) == pytest.approx(1/.0254, rel=.01)
    mapped = accept(draft, data, 10)
    request = request_from_document(mapped)
    assert request.origin.mapping.element == 2 and request.origin.mapping.station == 1
    checked = review(save_laminate_run(request, tmp_path))
    assert checked['mapping']['mesh'] == data['mesh'] and not checked['loads_edited']
    request.moment_n = (1,2,3)
    assert review(save_laminate_run(request, tmp_path))['loads_edited']
