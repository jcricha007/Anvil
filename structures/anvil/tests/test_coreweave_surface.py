import numpy as np
import pytest
from pathlib import Path
from anvil.coreweave_surface import surface, Sector, position
from test_coreweave_review import skin

SET = dict(version='coreweave-sector-1',zone='Skin',center_m=(0,0,0),tangent=(1,0,0),
           generator=(0,1,0),radius_m=.08,width_m=.04,arc_m=np.pi*.04,seam_rad=0,
           fiber_deg=0,stack_normal='outward',nx=8,ny=2,tip_force_n=(0,0,.1),tip_moment_nm=0)


@pytest.fixture
def curved(skin):
    from oxcart_coreweave.geometry_project import decode_project, encode_project, GeometryProject
    from oxcart_coreweave.step_preview import StepPreview, PreviewFace
    source = Path(__file__).resolve().parents[3]/'software/coreweave/examples/planar_skin.cwgeom'
    schedule = decode_project(source.read_bytes()).layups['Skin']
    def make(setup):
        p = Sector(**setup)
        faces = []
        for i in range(6):
            xyz = tuple(tuple((position(p,(i+x)*p.arc_m/6,y*p.width_m)*1000).tolist())
                        for x,y in ((0,0),(1,0),(1,1),(0,1)))
            faces.append(PreviewFace(i+1,xyz,((0,1,2),(0,2,3))))
        preview = StepPreview('arc.stl','a'*64,'fixture',tuple(faces))
        return encode_project(GeometryProject(preview,{f.id:'Skin' for f in faces},{'Skin':schedule}))
    return make


def test_seam_and_normal(curved):
    raw = curved(SET)
    a = surface(raw,SET)
    b = surface(raw,dict(SET,seam_rad=-1))
    assert len(a['stations'])==32 and a['mesh']==b['mesh']
    for point in a['stations']:
        assert np.dot(point['fiber'],point['axes'][2])==pytest.approx(0)
    with pytest.raises(ValueError,match='tolerance'):
        surface(raw,dict(SET,radius_m=.081))
