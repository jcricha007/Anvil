from hashlib import sha256
import json
from math import cos, sin
from zipfile import ZipFile

import pytest

from anvil.coreweave_verification import specimen
from oxcart_coreweave.fiber_frame import make_frame
from oxcart_coreweave.geometry_project import decode_project, encode_project
from oxcart_coreweave.ply_pattern import pattern, export, outline
from oxcart_coreweave.ply_regions import plan
from oxcart_coreweave.step_preview import PreviewFace, StepPreview
from oxcart_coreweave.transitions import screen
from test_coreweave_transitions import LIMITS


def example(raw):
    reviewed = plan(raw)
    checked = screen(raw, reviewed, LIMITS)
    return checked, pattern(raw, checked, reviewed["regions"][0]["id"])


def test_flat_dxf_round_trip_and_controls(tmp_path):
    raw = specimen()
    checked, view = example(raw)
    assert view["area_mm2"] == pytest.approx(20000)
    assert view["perimeter_mm"] == pytest.approx(600)
    assert view["max_edge_strain"] < 1e-10
    assert view["control_shear_deg"]["sphere"] == pytest.approx(7.166494591, abs=1e-7)
    path = tmp_path/"panel.zip"
    export(raw, checked, view, path)
    with ZipFile(path) as archive:
        report = json.loads(archive.read("pattern.json"))
        dxf = archive.read("review-mm.dxf")
        assert sha256(dxf).hexdigest() == report["dxf_sha256"]
        text = dxf.decode("ascii").splitlines()
        pairs = list(zip(text[::2], text[1::2]))
        assert ("70", "4") in pairs and ("70", "1") in pairs
        assert ("8", "GRAIN_REFERENCE") in pairs
        start = pairs.index(("70", "1"))+1
        for i, point in enumerate(report["contour_mm"]):
            assert tuple(float(v) for _, v in pairs[start+2*i:start+2*i+2]) == pytest.approx(point)
    with pytest.raises(FileExistsError):
        export(raw, checked, view, path)
    view["area_mm2"] *= 2
    with pytest.raises(ValueError, match="changed"):
        export(raw, checked, view, tmp_path/"tampered.zip")


def test_two_facet_cylinder_uses_chords():
    project = decode_project(specimen())
    angle = .2
    radius = 100
    rims = [(radius*sin(i*angle), radius*cos(i*angle)) for i in range(3)]
    faces = []
    for i, name in enumerate("AB"):
        (x, z), (xx, zz) = rims[i:i+2]
        points = ((x, 0, z), (xx, 0, zz), (xx, 50, zz), (x, 50, z))
        face = PreviewFace(i+1, points, ((0, 1, 2), (0, 2, 3)))
        faces.append(face)
        project.frames[name] = make_frame([face], [1, 0, 0])
    project.preview = StepPreview("facets.stl", "a"*64, "test", tuple(faces))
    _, view = example(encode_project(project))
    width = 4*radius*sin(angle/2)
    assert view["area_mm2"] == pytest.approx(width*50)
    assert view["area_mm2"] < 2*radius*angle*50
    assert view["perimeter_mm"] == pytest.approx(2*(width+50))
    assert view["max_grain_error_deg"] < 1e-7


def test_crossings_holes_and_failed_screen():
    raw = specimen()
    reviewed = plan(raw, [[]])
    failed = screen(raw, reviewed, LIMITS)
    with pytest.raises(ValueError, match="findings"):
        pattern(raw, failed, reviewed["regions"][0]["id"])
    with pytest.raises(ValueError, match="crosses"):
        outline([(0, 1), (1, 2), (2, 3), (3, 0)], [(0, 0), (2, 2), (0, 2), (2, 0)])
    with pytest.raises(ValueError, match="holes"):
        outline([(0, 1), (1, 2), (2, 0), (3, 4), (4, 5), (5, 3)], [(i, 0) for i in range(6)])


def test_angle_deficit_requires_a_cut():
    from oxcart_coreweave.ply_pattern import unfold
    project = decode_project(specimen())
    apex = (0, 0, 10)
    ring = [(10, 10, 0), (-10, 10, 0), (-10, -10, 0), (10, -10, 0)]
    faces, members = [], []
    for i, name in enumerate("ABCD"):
        face = PreviewFace(i+1, (apex, ring[i-1], ring[i]), ((0, 1, 2),))
        faces.append(face)
        project.frames[name] = make_frame([face], [1, 0, 0])
        project.layups[name] = project.layups["A"]
        project.zones[i+1] = name
        members.append(dict(zone=name, number=1))
    project.preview = StepPreview("cone.stl", "f"*64, "test", tuple(faces))
    with pytest.raises(ValueError, match="Non-developable"):
        unfold(project, dict(members=members))
