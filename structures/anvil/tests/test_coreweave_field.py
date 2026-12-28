from pathlib import Path
import pytest


@pytest.fixture
def two_zone(monkeypatch):
    root = Path(__file__).resolve().parents[3]/'software/coreweave'
    monkeypatch.syspath_prepend(str(root))
    from oxcart_coreweave.geometry_project import GeometryProject, encode_project
    from oxcart_coreweave.step_preview import StepPreview, PreviewFace
    from oxcart_coreweave.fiber_frame import make_frame

    def panel(split=50, angles=(0,90), reverse=False, thickness=.25):
        faces, schedules, frames = [], {}, {}
        for i, (name,lo,hi) in enumerate([('A',0,split),('B',split,100)]):
            face = PreviewFace(i+1,((0.,lo,0.),(200.,lo,0.),(200.,hi,0.),(0.,hi,0.)),
                               ((0,1,2),(0,2,3)))
            faces.append(face)
            frames[name] = make_frame([face],[1.,0.,0.],reverse=reverse)
            material = dict(id='UD',revision='1',source='synthetic',density_kg_m3=1600,
                            e1_pa=120e9,e2_pa=10e9,g12_pa=5e9,nu12=0.)
            schedules[name] = dict(core=None,plies=[dict(material=material,angle_deg=angles[i],
                                                          thickness_mm=thickness) for _ in range(4)])
        preview = StepPreview('two.stl','1'*64,'test',tuple(faces))
        return encode_project(GeometryProject(preview,{1:'A',2:'B'},schedules,frames=frames))
    return panel

import numpy as np
from anvil.coreweave_field import map_field, save_field, read_chunk
from anvil.coreweave_resultants import recover_patch
from anvil.airframe_shell_models import airframe_shell_case


def sample(raw, case='pull', stress=1e6):
    model = airframe_shell_case(configuration='curved_skin',radius_m=0,nx=2,ny=2,
                               length_m=.2,width_m=.1,origin=(0,.05,0))
    s = np.zeros((4,27,6))
    s[:,:,0] = stress
    s[:,:,3] = -1e4
    field = recover_patch(model,s,'skin',np.eye(3))
    field.update(case='fixture',mesh='mesh',patch='skin',evidence='synthetic',axes=np.eye(3))
    return map_field(raw,['A','B'],field,case)


def test_two_cases_and_ownership(two_zone,tmp_path):
    raw = two_zone()
    fields = [sample(raw),sample(raw,'push',-1e6)]
    assert sum(len(f['rows']) for f in fields)==72
    for i,f in enumerate(fields):
        assert {z:sum(r['zone']==z for r in f['rows']) for z in 'AB'} == {'A':18,'B':18}
        assert sum(r['weight_m2'] for r in f['rows']) == pytest.approx(.02)
        assert f['rows'][0]['loads'][2] == pytest.approx(-20)
        root = tmp_path/str(i)
        key = save_field(f,root)
        assert read_chunk(root,key,0)==f['rows']
        (root/'0.json').write_bytes(b'[]')
        with pytest.raises(ValueError):
            read_chunk(root,key,0)
    with pytest.raises(ValueError,match='Remesh'):
        sample(two_zone(split=40))
