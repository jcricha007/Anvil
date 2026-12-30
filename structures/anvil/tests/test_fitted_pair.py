"""A closed wall with independent native-format records. No CFD solver is invoked."""
import numpy as np
import pytest

pytest.importorskip("whisper.pressure_exchange")
from anvil import fitted_study
from test_fitted_assembly import TET, fixture, mesh
import test_pressure_exchange as su2
from test_whisper_guard import manufactured


def exterior(root, monkeypatch, *, points=TET, multiplier=1.):
    # Three tetrahedra span each triangular prism from the skin to a fixed outer shell.
    x = np.vstack((points, TET.mean(axis=0)+3*(TET-TET.mean(axis=0))))
    wall = [(0,1,2), (0,1,3), (0,2,3), (1,2,3)]
    cells = []
    for i,j,k in wall:
        for cell in ([i,j,k,k+4], [i,j,j+4,k+4], [i,i+4,j+4,k+4]):
            if np.linalg.det(x[cell[1:]]-x[cell[0]]) < 0:
                cell[0], cell[1] = cell[1], cell[0]
            cells.append("10 "+" ".join(map(str, cell))+f" {len(cells)}")
    data = ["NDIME= 3", "NELEM= 12", *cells, "NPOIN= 8"]
    data += [" ".join(map(str, pt))+f" {n}" for n, pt in enumerate(x)]
    data += ["NMARK= 2", "MARKER_TAG= interface", "MARKER_ELEMS= 4"]
    data += [f"5 {i} {j} {k}" for i,j,k in wall]
    data += ["MARKER_TAG= outer", "MARKER_ELEMS= 4"]
    data += [f"5 {i+4} {j+4} {k+4}" for i,j,k in wall]
    monkeypatch.setattr(su2, "MESH", ("\n".join(data)+"\n").encode())
    csv = "Global_Index,x,y,z,Pressure\n"+"".join(
        f"{k},{a},{b},{c},{101325-6*multiplier*(k == 1)}\n" for k, (a,b,c) in enumerate(points))
    root.mkdir()
    return su2.source(root, surface_csv=csv)


def installation(root, source, marker, monkeypatch, order="C3D4"):
    kit = root/"kit"
    cfg = fixture(kit).model_dump(mode="json")
    cfg.update(element_type=order, gravity=[0., 0., 0.], forces_n={"A": [0., 0., .001]},
               flight=dict(markers=[marker], reference_pa=101325., targets=["A"]))
    monkeypatch.setattr(fitted_study, "generate", mesh)
    path, pin = fitted_study.prepare(kit, cfg, root/"out", pressure_source=source)
    return fitted_study.study(path, solve_pin=pin, include_operators=True)


def pair(tmp_path, monkeypatch, *, multiplier=1., ratio=1.):
    root = tmp_path/"su2"
    source = exterior(root, monkeypatch)
    right = installation(root, source, "interface", monkeypatch)
    gas = 287.058*288.15
    leftroot = tmp_path/"foam"
    leftroot.mkdir()
    source = manufactured(leftroot, multiplier=multiplier, speed=ratio*.3*np.sqrt(1.4*gas), rho=101325./gas)
    left = installation(leftroot, source, "modelSurface", monkeypatch)
    return left, right


def test_closed_native_records(tmp_path, monkeypatch):
    for view in pair(tmp_path, monkeypatch):
        assert view["report"]["applied"]["force_n"] == pytest.approx([.0001, 0., .001], abs=1.e-12)


def plan(foam, su):
    from anvil.fitted_pair import Limits
    def case(v, name):
        return dict(directory=str(v["root"]), label=name, condition="one",
                    preview_sha256=v["preview"]["sha256"])
    return dict(openfoam=case(foam, "foam"), su2=case(su, "su"),
                limits={k: 1.e-8 for k in Limits.model_fields})


def test_matched_freestream_and_rejections(tmp_path, monkeypatch):
    from anvil.fitted_pair import compare
    from anvil.fitted_case import digest
    cfg = plan(*pair(tmp_path, monkeypatch))
    result = compare(cfg, tmp_path)
    data = result["data"]
    assert data["within_supplied_limits"] and not data["flight_qualified"]
    assert digest(data) == result["sha256"]
    assert set(data["errors"]) == set(cfg["limits"])
    with pytest.raises(ValueError, match="route"):
        compare(dict(cfg, su2=cfg["openfoam"]), tmp_path)
    with pytest.raises(ValueError, match="fingerprint"):
        compare(dict(cfg, su2=dict(cfg["su2"], preview_sha256="f"*64)), tmp_path)


def test_unmatched_pressure_and_flow(tmp_path, monkeypatch):
    from anvil.fitted_pair import compare
    cfg = plan(*pair(tmp_path, monkeypatch, multiplier=2.))
    data = compare(cfg, tmp_path)["data"]
    assert not data["within_supplied_limits"]
    assert data["openfoam_minus_su2"]["force_n"] == pytest.approx([.0001, 0., 0.], abs=1.e-11)
    assert {"force_n", "moment_nm", "nodal_load_l2_n", "stress_pa"} <= set(data["outside_limits"])
    other = tmp_path/"other"
    other.mkdir()
    shifted = plan(*pair(other, monkeypatch, ratio=1.1))
    with pytest.raises(ValueError, match="velocity"):
        compare(shifted, other)


def test_incomplete_wall():
    from anvil.fitted_pair import surface
    with pytest.raises(ValueError, match="closed"):
        surface(dict(points_m=TET, triangles=[[0, 1, 2]]))
