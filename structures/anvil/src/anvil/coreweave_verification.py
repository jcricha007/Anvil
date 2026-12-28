"""Generate a two-zone screening study and check the uniform strip limit."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

import numpy as np

from oxcart_coreweave.analysis_study import Study
from oxcart_coreweave.fiber_frame import make_frame
from oxcart_coreweave.geometry_project import GeometryProject, encode_project
from oxcart_coreweave.step_preview import PreviewFace, StepPreview

from .coreweave_analysis import compute, save, receipt
from .coreweave_pressure import bind


def specimen(angle=0):
    faces = tuple(PreviewFace(i+1, ((0,y,0),(200,y,0),(200,y+50,0),(0,y+50,0)),
                              ((0,1,2),(0,2,3))) for i, y in enumerate((0,50)))
    preview = StepPreview("strip.stl", sha256(repr(faces).encode()).hexdigest(), "synthetic-v1", faces)
    material = dict(id="UD", source="Synthetic only", revision="1", density_kg_m3=1600,
                    e1_pa=120e9, e2_pa=10e9, g12_pa=5e9, nu12=0.)
    stacks = {k: dict(core=None, plies=[dict(angle_deg=a, material=material, thickness_mm=.25)
                                      for _ in range(4)]) for k, a in zip("AB", (0, angle))}
    frames = {k: make_frame([face], [1,0,0]) for k, face in zip("AB", faces)}
    return encode_project(GeometryProject(preview, {1:"A", 2:"B"}, stacks, frames=frames))


def request(sign, nx=4):
    setup = dict(version="coreweave-flat-1", zones=["A","B"], origin_m=[0,0,0],
                 axis_x=[1,0,0], axis_y=[0,1,0], length_m=.2, width_m=.1, nx=nx, ny=nx//2,
                 tip_force_n=[0,0,0], tip_moment_nm=0, extension_m=None)
    packet = dict(format="whisper-pressure-surface", schema_version=1, units="SI",
                  normal_convention="solid_outward", marker="synthetic",
                  reference_pressure_pa=101325, absolute_pressure_pa=[101335+sign*i for i in (-8,-8,8,8)],
                  points_m=[[0,0,0],[.2,0,0],[.2,.1,0],[0,.1,0]], triangles=[[0,1,2],[0,2,3]])
    return dict(case={0:"uniform", 1:"rising", -1:"falling"}[sign], setup=bind(setup, packet), policy={})


def example(root, angle):
    root.mkdir()
    raw = specimen(angle)
    study = Study(root/"panel.cwstudy")
    for sign in (0, 1, -1):
        load = request(sign)
        folder = root/load["case"]
        save(raw, load, folder)
        study.add(folder, receipt(folder), load["case"])
    study.save()
    return study.path


def beam(n=32):
    """Independent Euler-Bernoulli assembly. SI, EI = 1 N m², line load = -1 N/m."""
    h = .2/n
    stiffness = np.zeros((2*n+2, 2*n+2))
    rhs = np.zeros(2*n+2)
    local = np.array([[12,6*h,-12,6*h], [6*h,4*h*h,-6*h,2*h*h],
                      [-12,-6*h,12,-6*h], [6*h,2*h*h,-6*h,4*h*h]])/h**3
    for i in range(n):
        block = slice(2*i, 2*i+4)
        stiffness[block, block] += local
        rhs[block] -= h/12*np.array([6,h,6,-h])
    u = np.zeros_like(rhs)
    u[2:] = np.linalg.solve(stiffness[2:,2:], rhs[2:])
    # End moment at x=50 mm from nodal equilibrium, including distributed load.
    start = 2*(n//4)
    moment = local[1]@u[start:start+4] + h*h/12
    return [float(u[-2]), float(moment*6/(.1*.001**2))]


def sample(raw, nx):
    result = compute(raw, request(0, nx))
    report = result["map"]
    ny, h = nx//2, .2/nx
    # Right-hand cubic curvature at (50,50) mm on the centreline.
    u = np.asarray(result["displacements"]).reshape(nx+1, ny+1, 6)[:, ny//2]
    left, right = u[nx//4:nx//4+2, 2:4]
    curvature = (6*(right[0]-left[0])-h*(4*left[1]+2*right[1]))/h**2
    peak = max(report["rows"].values(), key=lambda r: r["score"])
    return dict(mesh=[nx,ny], tip_m=float(u[-1,2]), stress_pa=float(-120e9*.0005*curvature),
                peak_m=peak["position_m"], peak_pa=peak["score"], checks=report["summary"]["checks"],
                transfer=result["transfer"]["relative_errors"])


def assess(meshes):
    reference = beam()
    # D11 = 10 N m, uniform pressure 10 Pa. Top fibre at x = 50 mm.
    exact = [-10*.2**4/(8*10), 120e9*.0005*10*.15**2/(2*10)]
    measurements = [[m["tip_m"], m["stress_pa"]] for m in meshes]

    def relative(a, b):
        return [abs((x-y)/y) if y else 1. for x, y in zip(a, b)]

    change = relative(measurements[-2], measurements[-1])
    errors = [relative(pair, reference) for pair in measurements]
    analytical = [relative(pair, exact) for pair in (reference, measurements[-1])]
    ok = (len(meshes) == 3 and all(0 <= v < .01 for v in change)
          and all(0 <= v < .02 for pair in [errors[-1], *analytical] for v in pair)
          and all(0 <= v < 1e-4 for m in meshes for v in [m["checks"]["force"], m["checks"]["moment"],
                                                          m["checks"]["energy"], *m["transfer"]]))
    return dict(verified=ok, scope="Uniform aligned strip only", quantities=["tip_m","stress_pa"],
                analytical=exact, beam=reference, meshes=meshes, change=change,
                relative_to_beam=errors, relative_to_analytical=analytical)


def generate(root):
    root = root.resolve()
    root.mkdir(parents=True)
    baseline = example(root/"baseline", 0)
    example(root/"revision", 90)
    raw = (baseline.parent/"uniform"/"panel.cwgeom").read_bytes()
    report = assess([sample(raw, nx) for nx in (4,8,16)])
    (root/"verification.json").write_text(json.dumps(report, indent=2, allow_nan=False), encoding="utf8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    checks = generate(parser.parse_args().output)
    print(json.dumps(checks, indent=2))
    raise SystemExit(0 if checks["verified"] else 1)
