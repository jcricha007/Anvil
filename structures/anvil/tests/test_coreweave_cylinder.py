from test_coreweave_review import skin
from math import pi, sin, cos
from types import SimpleNamespace

import numpy as np
import pytest
from anvil.composite_laminates import example_laminate, laminate_stiffness
from anvil.coreweave_cylinder import sector


def test_flat_and_quarter_circle():
    req = example_laminate()
    a,_,d,_ = laminate_stiffness(req)
    r, width, force = .08, .04, .1
    ea, ei = width*a[0,0], width*d[0,0]
    flat = sector(req,1e9,r,width,[0,0,force],0,256)
    assert flat['displacement_m'][2] == pytest.approx(force*r**3/(3*ei),rel=1e-5)
    # Integral of sin^2(theta) and (1 - sin(theta))^2 over a quarter turn.
    target = force*(r*pi/(4*ea) + r**3*(3*pi/4-2)/ei)
    errors = []
    for n in (8,32,256):
        curved = sector(req,r,r*pi/2,width,[0,0,force],0,n)
        errors.append(abs(curved['displacement_m'][2]/target-1))
    assert errors[0] > errors[1] > errors[2] and errors[2] < 2e-5
    rotated = sector(req,r,r*pi/2,width,[force,0,0],0,256,(0,0,-1),(0,1,0))
    x,y,z = curved['displacement_m']
    np.testing.assert_allclose(rotated['displacement_m'], [z,y,-x], atol=1e-14)


def test_coupling():
    req = example_laminate()
    req.plies = req.plies[:4]
    samples = []
    for _ in range(2):
        response = sector(req,.1,.1,.04,[0,0,0],.0001,8)
        samples.append(response['membrane_strain_curvature_per_m'][0])
        req.plies.reverse()
    assert abs(samples[0][0]) > 1e-12
    np.testing.assert_allclose(samples[0],np.array(samples[1])*[-1,1])
    with pytest.raises(ValueError):
        sector(req,.1,.1,.04,[0,1,0],0,8)


def test_transport_and_seams(skin):
    from oxcart_coreweave.curved_frame import transport
    def face(i):
        def p(n,y):
            return (sin(n*.2),y,cos(n*.2))
        return SimpleNamespace(points_mm=[p(i,0),p(i+1,0),p(i+1,1),p(i,1)],
                               triangles=[(0,1,2),(0,2,3)])
    faces = [face(i) for i in range(5)]
    for i,(_, frame) in enumerate(transport(faces,[1,0,0])):
        theta = (i//2+.5)*.2
        np.testing.assert_allclose(frame['x'],[cos(theta),0,-sin(theta)],atol=1e-12)
    with pytest.raises(ValueError,match='seam'):
        transport([faces[0],faces[2]],[1,0,0])
    faces[1].triangles[0] = (0,2,1)
    with pytest.raises(ValueError,match='Flipped'):
        transport(faces,[1,0,0])


def test_temporary_preview(skin, monkeypatch):
    from pathlib import Path
    import tkinter as tk
    from oxcart_coreweave.geometry_workbench import GeometryWorkbench
    from oxcart_coreweave.geometry_project import read_project
    root = tk.Tk()
    root.withdraw()
    try:
        app = GeometryWorkbench(root)
        example = Path(__file__).resolve().parents[3]/'software/coreweave/examples/planar_skin.cwgeom'
        app.install_project(read_project(example))
        app.select_faces({1})
        monkeypatch.setattr('tkinter.simpledialog.askstring', lambda *a, **kw: '1 0 0 45')
        app.curved_preview()
        assert len(app.canvas.find_withtag("fiber-frame")) == 1 and not app.dirty
        app.select_faces({2})
        assert app._curved is None
    finally:
        root.destroy()
