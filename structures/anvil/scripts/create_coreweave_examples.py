"""Write new synthetic snapshots and requests for the Coreweave panel menu."""
import argparse
from hashlib import sha256
import json
from math import sin,cos,pi
from pathlib import Path

from oxcart_coreweave.geometry_project import GeometryProject,encode_project,decode_project
from oxcart_coreweave.step_preview import StepPreview,PreviewFace
from oxcart_coreweave.fiber_frame import make_frame

EXAMPLES = Path(__file__).resolve().parents[3]/'software/coreweave/examples'


def example(root,name,faces,zones,stacks,setup):
    preview = StepPreview(name+'.stl',sha256(repr(faces).encode()).hexdigest(),'synthetic-v1',tuple(faces))
    frames = {} if name=='sector' else {
        label:make_frame([f for f in faces if zones[f.id]==label],[1,0,0]) for label in stacks}
    project = GeometryProject(preview,zones,stacks,frames=frames)
    (root/(name+'.cwgeom')).write_bytes(encode_project(project))
    request = dict(case='demo',setup=setup,policy={})
    (root/(name+'.json')).write_text(json.dumps(request,indent=2),encoding='utf8')


def create(root):
    root.mkdir(parents=True,exist_ok=False)
    triangles = ((0,1,2),(0,2,3))
    frame = dict(origin_m=[0,0,0],axis_x=[1,0,0],axis_y=[0,1,0])
    material = dict(id='UD',source='Synthetic only',revision='1',density_kg_m3=1600,
                    e1_pa=120e9,e2_pa=10e9,g12_pa=5e9,nu12=0.)
    faces = [PreviewFace(i+1,((0,y,0),(200,y,0),(200,y+50,0),(0,y+50,0)),triangles)
             for i,y in enumerate((0,50))]
    for name,angles in [('baseline',(0,90)),('revision',(90,0))]:
        stacks = {key:dict(core=None,plies=[dict(angle_deg=a,material=material,thickness_mm=.25)
                                          for _ in range(4)]) for key,a in zip('AB',angles)}
        example(root,name,faces,{1:'A',2:'B'},stacks,dict(version='coreweave-flat-1',zones=['A','B'],
            nx=4,ny=2,length_m=.2,width_m=.1,tip_force_n=[0,0,0],tip_moment_nm=0,extension_m=.00002,**frame))

    stack = decode_project((EXAMPLES/'planar_skin.cwgeom').read_bytes()).layups['Skin']
    faces = []
    for i in range(12):
        points = tuple((80*sin((i+x)*pi/24),40*y,80*cos((i+x)*pi/24))
                       for x,y in ((0,0),(1,0),(1,1),(0,1)))
        faces.append(PreviewFace(i+1,points,triangles))
    example(root,'sector',faces,{f.id:'Skin' for f in faces},{'Skin':stack},dict(
        version='coreweave-sector-1',zone='Skin',center_m=[0,0,0],tangent=[1,0,0],generator=[0,1,0],
        radius_m=.08,width_m=.04,arc_m=pi*.04,seam_rad=0,fiber_deg=0,stack_normal='outward',
        nx=16,ny=2,tip_force_n=[0,0,.1],tip_moment_nm=0))

    raw = (EXAMPLES/'sandwich_core_demo.json').read_bytes()
    core = dict(card_utf8=raw.decode(),card_sha256=sha256(raw).hexdigest(),thickness_mm=12,after_ply=10)
    skin = dict(material,nu12=.3,density_kg_m3=1580,e1_pa=125e9,e2_pa=8.5e9,g12_pa=4.5e9)
    stack = dict(core=core,plies=[dict(material=skin,angle_deg=0,thickness_mm=.2) for _ in range(20)])
    face = PreviewFace(1,((0,0,0),(280,0,0),(280,40,0),(0,40,0)),triangles)
    for name,mode in [('sandwich','plate'),('strip','free-moment-strip')]:
        example(root,name,[face],{1:'Panel'},{'Panel':stack},dict(version='coreweave-sandwich-1',
            zone='Panel',nx=32,ny=4,length_m=.28,width_m=.04,force_n=100,ribbon_deg=0,
            platen_pa=100000,interface='perfect',mode=mode,**frame))


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output',type=Path)
    create(parser.parse_args().output)
