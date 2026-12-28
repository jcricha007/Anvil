from hashlib import sha256
import json
from pathlib import Path
import pytest
from anvil.coreweave_sandwich_zone import prepare

SETUP = dict(version='coreweave-sandwich-1',zone='Panel',origin_m=(0,0,0),axis_x=(1,0,0),
             axis_y=(0,1,0),length_m=.28,width_m=.04,nx=16,ny=2,force_n=100,
             ribbon_deg=0,interface='perfect',platen_pa=100000,mode='free-moment-strip')


@pytest.fixture
def sandwich(monkeypatch):
    root = Path(__file__).resolve().parents[3]/'software/coreweave'
    monkeypatch.syspath_prepend(str(root))
    from oxcart_coreweave.step_preview import StepPreview, PreviewFace
    from oxcart_coreweave.geometry_project import GeometryProject, encode_project
    from oxcart_coreweave.fiber_frame import make_frame

    def create(thickness=12,missing=None,after=10):
        face = PreviewFace(1,((0,0,0),(280,0,0),(280,40,0),(0,40,0)),((0,1,2),(0,2,3)))
        preview = StepPreview('strip.stl','e'*64,'synthetic',(face,))
        raw = (root/'examples/sandwich_core_demo.json').read_bytes()
        if missing:
            card = json.loads(raw)
            del card['properties'][missing]
            raw = json.dumps(card).encode()
        core = dict(after_ply=after,thickness_mm=thickness,card_utf8=raw.decode(),card_sha256=sha256(raw).hexdigest())
        material = dict(id='UD',source='Synthetic',revision='1',density_kg_m3=1580,e1_pa=125e9,e2_pa=8.5e9,
                        nu12=.3,g12_pa=4.5e9)
        plies = [dict(material=material,angle_deg=0,thickness_mm=.2) for i in range(20)]
        return encode_project(GeometryProject(preview,{1:'Panel'},{'Panel':dict(core=core,plies=plies)},
                              frames={'Panel':make_frame([face],[1,0,0])}))
    return create


def test_pinned_sandwich(sandwich):
    data = prepare(sandwich(),SETUP)
    assert len({p['ply_id'] for p in data['layers']})==20
    assert data['layers'][10]['side']=='top'
    assert data['platen_shortening_m']==pytest.approx(.012*1e5/450e6)
    assert prepare(sandwich(8),SETUP)['core_id']==data['core_id']
    assert prepare(sandwich(),dict(SETUP,ribbon_deg=90))['shear_n_m'][0][0]==pytest.approx(.012*105e6)
    for raw in (sandwich(after=0),sandwich(missing='compression_modulus_t_mpa'),
                sandwich(missing='shear_modulus_wt_mpa')):
        with pytest.raises(ValueError):
            prepare(raw,SETUP)
    with pytest.raises(ValueError):
        prepare(sandwich(),dict(SETUP,interface='slip'))
