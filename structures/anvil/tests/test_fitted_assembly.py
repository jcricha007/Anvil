"""Independent checks of the installed linear solve, contacts and sealed workflow."""
from base64 import b64encode
from hashlib import sha256
import json

import numpy as np
import pytest

pytest.importorskip("scipy")
from anvil.fitted_case import Setup, digest, materials, read_kit
from anvil.fitted_elasticity import blocks, gradients
from anvil.fitted_links import affine, joints
from anvil.fitted_mesh import orient
from anvil import fitted_study as study
from anvil.fitted_worker import compare
from anvil.helix_connections import Card

CARD = dict(name="test", E_GPa=1., nu=0., density_kg_m3=1200.)
TET = np.array([[0., 0., 0.], [.01, 0., 0.], [0., .01, 0.], [0., 0., .01]])
CELLS = np.array([[0, 1, 2, 3], [4, 6, 5, 7]], dtype=np.int32)


def mesh(*args):
    return np.vstack((TET, TET*[1, 1, -1])), CELLS.copy(), [
        dict(name=name, role="skin", parent="Wing", start=4*j, end=4*j+4,
             first=j, stop=j+1, volume_error=0.) for j, name in enumerate(["A", "B"])]


def fixture(root, *, installation=None, other=None):
    root.mkdir()
    plan = dict(design_sha256="a"*64, materials={"A": CARD, "B": CARD}, joints={"A|B": dict(method="Bonded")})
    if other is not None:
        plan["equipment"] = other
    record = dict(version=1, units="SI", plan_sha256=digest(plan), design_sha256=plan["design_sha256"],
        parts=[], patches={"A|B": [[u, v, 0., .00005/3] for u, v in [(0., 0.), (.01, 0.), (0., .01)]]},
        schedules={})
    for name in ["A", "B"]:
        data = name.encode()
        (root/f"part-{name}.step").write_bytes(data)
        record["parts"].append(dict(name=name, role="skin", parent="Wing", volume_mm3=1000./6,
                                    centroid_mm=[2.5, 2.5, 2.5 if name == "A" else -2.5],
                                    sha256=sha256(data).hexdigest()))
    text = ("id,a,b,contact_body,method,adhesive_mm,fasteners,hole_mm,area_mm2\n"
            "A|B,A,B,B,Bonded,0.1,0,0,50\n")
    for filename in ("connections.csv", "fasteners.csv", "bores.csv"):
        value = text.encode() if filename == "connections.csv" else b"joint,index\n"
        (root/filename).write_bytes(value)
        record["schedules"][filename] = sha256(value).hexdigest()
    if installation is not None:
        record.update(version=2, installation=installation)
    raw = json.dumps(record).encode()
    (root/"load-path.json").write_bytes(raw)
    body = json.dumps(dict(version=1, bodies=["A", "B"], channels=[], studies=[],
            installation_sha256=sha256(raw).hexdigest(), design_sha256=plan["design_sha256"],
            plan_sha256=digest(plan))).encode()
    head = b"ISO-10303-21;\n"
    step = head+b"/*HELIX-CONNECTIONS-1 "+sha256(head+body).hexdigest().encode()+b" "+b64encode(body)+b"*/\n"
    pin = sha256(step).hexdigest()
    (root/"structure.step").write_bytes(step)
    (root/"structure.json").write_text(json.dumps(dict(format="helix-structure", version=1, units="mm",
        design_sha256=plan["design_sha256"], connections=dict(plan=plan), assembly=dict(sha256=pin))))
    return Setup(supports=[dict(part="B")], reviewed_step_sha256=pin)


def test_tetra_energy_and_rigid_motion():
    grad, vol = gradients(TET, CELLS[:1])
    matrix, = blocks(grad, vol, Card(**CARD))
    assert vol[0] == pytest.approx(1.e-6/6.)
    assert np.allclose(matrix, matrix.T)
    assert np.linalg.matrix_rank(matrix) == 6
    du = np.cross(TET, [.1, .2, .3])+[.01, .1, -.01]
    assert np.max(abs(matrix@du.ravel())) < 1.e-8
    strain = TET*[0., 0., .001]
    assert strain.ravel()@matrix@strain.ravel() == pytest.approx(1.e9*.001**2*vol[0])


def test_affine_and_gap():
    p = np.array([[.003, .004, .0001]])
    w = affine(TET, np.arange(4), p, .01)
    assert np.allclose(w@TET, p) and w.sum() == pytest.approx(1.)
    with pytest.raises(ValueError, match="Closest"):
        affine(TET, np.arange(4), p+1, .001)
    with pytest.raises(ValueError, match="volume error"):
        orient(TET, CELLS[:1].copy(), 1.)


@pytest.mark.parametrize("name", ["part-A.step", "load-path.json", "structure.step", "bores.csv"])
def test_digest_before_meshing(tmp_path, name):
    root = tmp_path/"kit"
    fixture(root)
    assert len(read_kit(root)["parts"]) == 2
    with (root/name).open("ab") as f:
        f.write(b" ")
    with pytest.raises(ValueError, match="changed"):
        read_kit(root)


def test_no_silent_load_path_or_missing_material(tmp_path):
    setup = fixture(tmp_path/"kit")
    kit = read_kit(tmp_path/"kit")
    x, _, bodies = mesh()
    kit["contacts"][0]["method"] = "Unattached"
    with pytest.raises(ValueError, match="no route"):
        joints(x, bodies, kit, setup)
    kit["plan"]["materials"]["A"]["E_GPa"] = None
    with pytest.raises(ValueError, match="isotropic"):
        materials(kit, setup)
    setup.overrides["A"] = Card(**CARD)
    assert set(materials(kit, setup)) == {"A", "B"}


def test_preview_solve_and_replay(tmp_path, monkeypatch):
    kit = tmp_path/"kit"
    setup = fixture(kit)
    monkeypatch.setattr(study, "generate", mesh)
    path, pin = study.prepare(kit, setup, tmp_path/"runs")
    with pytest.raises(ValueError, match="preview changed"):
        study.study(path, solve_pin="f"*64)
    assert not (path/"solution").exists()
    value = study.study(path, solve_pin=pin)
    result = value["report"]
    assert result["reaction"]["force_n"][2] == pytest.approx(2*1200.*1.e-6/6*9.80665)
    assert result["connections"][0]["force_on_a_n"][2] == pytest.approx(result["reaction"]["force_n"][2]/2)
    assert result["max_displacement_m"] > 0 and max(result["relative_errors"].values()) < 1.e-8
    assert study.study(path)["report"] == result
    with pytest.raises(ValueError, match="same STEP"):
        compare(value, value)
    with (path/"solution"/"displacement.npy").open("ab") as f:
        f.write(b" ")
    with pytest.raises(ValueError, match="Changed"):
        study.study(path)
