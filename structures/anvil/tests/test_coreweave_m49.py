from dataclasses import replace
from math import dist
import pytest
from anvil.coreweave_verification import specimen
from oxcart_coreweave.geometry_project import decode_project, encode_project
from oxcart_coreweave.mesh_drape import drape


def test_doubly_curved_mesh_and_flat_control():
    args = ("A", [0, 0, 0], [1, 0, 0], 4, 4, 10, 1)
    flat = drape(specimen(), *args)
    assert abs(flat["worst"]["shear_deg"]) < 1e-7
    p = decode_project(specimen())
    face = p.preview.faces[0]
    pts = tuple((x, y, (x*x+y*y)/200) for y in range(0, 61, 10) for x in range(0, 61, 10))
    tris = tuple(t for i in range(42) if i%7 < 6 for t in ((i, i+1, i+8), (i, i+8, i+7)))
    p.preview = replace(p.preview, faces=(replace(face, points_mm=pts, triangles=tris), p.preview.faces[1]))
    p.frames.pop("A")
    net = drape(encode_project(p), "A", [10, 10, 1], *args[2:])
    assert net["locked_cells"] > 0
    with pytest.raises(ValueError, match="leaves"):
        drape(encode_project(p), *args)
    for a, b in zip(net["grid_mm"], net["grid_mm"][1:]):
        assert all(abs(dist(u, v)-10) < 1e-6 for u, v in zip(a, b))
    with pytest.raises(ValueError):
        drape(specimen(), "A", [0, 0, 0], [1, 0, 0], 2, 6, 10, 30)
