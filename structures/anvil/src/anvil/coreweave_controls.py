"""Reproducible synthetic flat and restrained sector reviews."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import platform

import numpy as np
import scipy
from oxcart_coreweave.analysis_study import Study, encode
from oxcart_coreweave.geometry_project import GeometryProject, encode_project
from oxcart_coreweave.step_preview import PreviewFace, StepPreview
from .coreweave_analysis import compute, save, receipt
from .coreweave_verification import generate
from .coreweave_surface import position
from .coreweave_screen import section_request
from .composite_laminates import analyze_laminate

L = np.pi*.04


def setup(nx, end=100., start=100., angle=0.):
    return dict(version="coreweave-radial-1",zone="Skin",center_m=[0,0,0],tangent=[1,0,0],
                generator=[0,1,0],radius_m=.08,width_m=.04,arc_m=L,seam_rad=0.,fiber_deg=angle,
                stack_normal="outward",nx=nx,ny=1,tip_force_n=[0,0,0],tip_moment_nm=0.,
                radial_pa=[[0.,start],[L,end]])


def specimen(revision=False):
    from .coreweave_radial import Radial
    p = Radial(**setup(8))
    faces = tuple(PreviewFace(i+1,tuple(tuple(position(p,(i+x)*L/12,y*.04)*1000)
                    for x,y in ((0,0),(1,0),(1,1),(0,1))),((0,1,2),(0,2,3))) for i in range(12))
    preview = StepPreview("sector.stl",sha256(repr(faces).encode()).hexdigest(),"synthetic-v1",faces)
    card = dict(id="demo-ud", revision="1", source="Synthetic training data only",
                density_kg_m3=1600,e1_pa=135e9,e2_pa=10e9,g12_pa=5e9,nu12=.3)
    angles = [90 if revision else 0,45,-45,0 if revision else 90]
    layup = dict(core=None,plies=[dict(material=card,angle_deg=a,thickness_mm=.125)
                                 for a in angles+angles[::-1]])
    return encode_project(GeometryProject(preview,{f.id:"Skin" for f in faces},{"Skin":layup}))


def sector_study(path, revision):
    path.mkdir(parents=True)
    study = Study(path/"panel.cwstudy")
    raw = specimen(revision)
    for name,start,end in (("uniform",100,100),("outward",-100,-100),("ramp",30,100)):
        folder = path/name
        save(raw, dict(case=name,setup=setup(16,end,start),policy={}), folder)
        study.add(folder,receipt(folder),name)
    study.save()


def measure(raw, nx):
    result = compute(raw,dict(case="uniform",setup=setup(nx),policy={}))
    summary = result["map"]["summary"]
    field = result["field"]
    # Interpolate signed longitudinal stress on the positive face of the outer 0 degree ply.
    stress = []
    for row in field["rows"][nx-1:nx+1]:
        section = analyze_laminate(section_request(field["drafts"]["Skin"],row["loads"]))
        stress.append(section["plies"][-1]["faces"][-1]["stress_12_pa"][0])
    peak = max(result["map"]["rows"].values(),key=lambda row:row["score"])
    return dict(nx=nx,tip_m=summary["tip_m"][2],stress_pa=float(np.mean(stress)),
                peak_position_m=peak["position_m"],peak_pa=peak["score"],work_error=summary["work_error"],
                balance=summary["pressure"]["relative_errors"])


def assess(rows):
    # Closed-form resultants at the mid-arc cut, constrained symmetric control layup.
    a,d,r,q = 57994966.44295302,8.016507620246086,.08,100.
    n = -q*r*(1-2**-.5)
    m = -r*n
    q11 = 135e9/(1-.3**2*10/135)
    target = dict(tip_m=q*r*r*(1-np.pi/4)/a-q*r**4*(3*np.pi/4-2)/d,
                  stress_pa=q11*(n/a+.0005*m/d))
    errors = {k:abs(rows[-1][k]/v-1) for k,v in target.items()}
    change = {k:abs(rows[-2][k]/rows[-1][k]-1) for k in target}
    verified = ([row["nx"] for row in rows] == [8,16,32,64]
                and all(0 <= v < 1e-4 for row in rows for v in [*row["balance"],row["work_error"]])
                and all(v < .01 for v in change.values()) and all(v < .02 for v in errors.values()))
    return dict(scope="Uniform restrained quarter-cylinder control only",verified=verified,meshes=rows,
                reference=target,relative_error=errors,change=change)


def build(root):
    from skyfall.panel_review import export
    root = root.resolve()
    root.mkdir(parents=True)
    flat = generate(root/"flat")
    for role in ("baseline","revision"):
        sector_study(root/"sector"/role,role=="revision")
    raw = (root/"sector/baseline/uniform/panel.cwgeom").read_bytes()
    sector = assess([measure(raw,n) for n in (8,16,32,64)])
    for name,report in (("flat",flat),("sector",sector)):
        path = root/name
        report.update(runtime=dict(python=platform.python_version(),numpy=np.__version__,scipy=scipy.__version__),
                      solver=json.loads((path/"baseline/uniform/request.json").read_bytes())["setup"]["version"],
                      control_sha256=sha256((path/"baseline/uniform/result.json").read_bytes()).hexdigest())
        (path/"verification.json").write_bytes(encode(report))
        export(path/"revision/panel.cwstudy",path/"baseline/panel.cwstudy",root/(name+"-review"),
               benchmark=report)
    return flat["verified"] and sector["verified"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    raise SystemExit(0 if build(parser.parse_args().output) else 1)
