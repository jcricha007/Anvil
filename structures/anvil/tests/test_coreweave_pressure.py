from copy import deepcopy

import numpy as np
import pytest

from anvil.coreweave_panel import Panel, grid
from anvil.coreweave_pressure import transfer
from test_coreweave_panel import P, two_zone

UNLOADED = dict(P, nx=3, ny=4, extension_m=None)


def patch(sign=0, diagonal=0):
    q = [10-sign*8, 10-sign*8, 10+sign*8, 10+sign*8]
    return dict(format="whisper-pressure-surface", schema_version=1, units="SI",
                normal_convention="solid_outward", marker="synthetic",
                reference_pressure_pa=101325, absolute_pressure_pa=[101325+x for x in q],
                points_m=[[0,0,0],[.2,0,0],[.2,.1,0],[0,.1,0]],
                triangles=[[[0,1,2],[0,2,3]], [[0,1,3],[1,2,3]]][diagonal])


@pytest.mark.parametrize("sign", [-1,0,1])
def test_conservation_and_virtual_work(sign):
    forces, audit = transfer(UNLOADED, patch(sign))
    np.testing.assert_allclose(forces, transfer(UNLOADED, patch(sign, 1))[0], atol=1e-14)
    np.testing.assert_allclose(audit["force_n"], [0,0,-.2], atol=1e-12)
    np.testing.assert_allclose(audit["moment_nm"], [-sign*.016/6,.02,0], atol=1e-12)
    # Exact virtual work for w=x³y², including both slopes and twist.
    x, y = grid(Panel(**UNLOADED))[2].T
    d = np.column_stack([x**3*y**2, 3*x**2*y**2, 2*x**3*y, 6*x**2*y])
    exact = -.2**4/4 * .1**3 * (10/3 + 8*sign/6)
    assert (d*forces[:, 2:]).sum() == pytest.approx(exact, rel=1e-10, abs=1e-16)


@pytest.mark.parametrize("error", ["gap","offset","flip","duplicate","units","load","overhang"])
def test_refuse(error):
    x = deepcopy(patch())
    if error == "gap":
        x["triangles"].pop()
    if error == "offset":
        for point in x["points_m"]:
            point[2] = .001
    if error == "flip":
        x["triangles"] = [t[::-1] for t in x["triangles"]]
    if error == "duplicate":
        x["triangles"].append(x["triangles"][0])
    if error == "units":
        x["units"] = "mm"
    if error == "overhang":
        x["points_m"][1][0] = .25
    with pytest.raises(ValueError):
        transfer(P if error == "load" else UNLOADED, x)


def test_pressure_response_and_replay(two_zone, tmp_path, monkeypatch):
    from anvil import coreweave_pressure as cp
    from anvil.coreweave_analysis import save, replay
    from oxcart_coreweave.workspace_mesh import Panel as Viewer
    from oxcart_coreweave.geometry_project import decode_project
    raw = two_zone(angles=(0, 0))
    base = dict(case="uniform", setup=UNLOADED, policy={})
    monkeypatch.setattr(cp, "capture", lambda folder: patch())
    request, audit = cp.preview(raw, base, tmp_path)
    monkeypatch.setattr(cp, "capture", lambda folder: patch(1))
    with pytest.raises(ValueError, match="changed"):
        cp.preview(raw, base, tmp_path, audit["source"])
    path = tmp_path/"uniform"
    result = save(raw, request, path)
    assert result["map"]["summary"]["tip_m"][2] == pytest.approx(-.0002, rel=1e-7)
    assert result["map"]["summary"]["reaction_n"][2] == pytest.approx(.2)
    assert replay(path)["transfer"] == audit
    panel = Viewer.load(decode_project(raw), path)
    assert "gauge" in panel.boundaries()[2]
    assert len(panel.report["translations_m"]) == 20
    request["setup"]["pressure"]["reference_pressure_pa"] += 1
    with pytest.raises(ValueError, match="changed"):
        save(raw, request, tmp_path/"changed")
