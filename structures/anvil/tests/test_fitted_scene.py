from hashlib import sha256

import numpy as np
import pytest

pytest.importorskip("scipy")
from anvil.fitted_scene import member_loads, surfaces, vectors
from anvil.fitted_elasticity import wrench
from test_fitted_assembly import mesh


def test_surface_source_and_inventory(tmp_path):
    kit = dict(parts=[dict(name="Wing.Skin")])
    assert not surfaces(tmp_path, kit)
    path = tmp_path/"preview.npz"
    def write(values, name="Wing.Skin"):
        np.savez_compressed(path, **{name: values})
        kit["surface_sha256"] = sha256(path.read_bytes()).hexdigest()
    faces = np.arange(18, dtype=np.float32).reshape(2, 3, 3)
    write(faces)
    assert np.array_equal(surfaces(tmp_path, kit)["Wing.Skin"], faces.reshape(6, 3))
    path.write_bytes(b"changed")
    with pytest.raises(ValueError, match="changed"):
        surfaces(tmp_path, kit)
    write(faces, "Incorrect")
    with pytest.raises(ValueError, match="inventory"):
        surfaces(tmp_path, kit)
    for invalid in (faces.astype(np.float64), faces.reshape(3, 2, 3), faces*np.nan):
        write(invalid)
        with pytest.raises(ValueError):
            surfaces(tmp_path, kit)


def test_resultants_preserve_origin_and_member_filter():
    x, _, bodies = mesh()
    forces = np.arange(24, dtype=float).reshape(8, 3)
    origin = (.12, -.2, 0.)
    rows = member_loads(x, bodies, forces, np.array([4, 5, 7]), origin)
    assert not rows["A"]["fixed_sample"]
    assert rows["B"]["fixed_sample"] == [4, 5, 7]
    for key, total in wrench(x, forces, origin).items():
        assert np.sum([r["applied"][key] for r in rows.values()], axis=0) == pytest.approx(total)
    p, f, scale = vectors(rows, "applied", "B")
    assert f.shape == p.shape == (1, 3)
    assert f[0] == pytest.approx(forces[4:].sum(axis=0))
    assert scale == pytest.approx(np.linalg.norm(f))
    assert vectors(rows, "reaction")[2] == 0


def test_assembly_filter_and_force_readout():
    from types import SimpleNamespace
    import os
    if os.getenv("ANVIL_QT_TEST") != "1":
        pytest.skip("requires Qt")
    Q = pytest.importorskip("PySide6.QtWidgets")
    from anvil.fitted_scene_ui import AssemblyPage
    app = Q.QApplication.instance() or Q.QApplication([])
    x, _, bodies = mesh()
    for part in bodies:
        part["volume_mm3"] = 1000./6
    member = Q.QComboBox()
    member.addItem("All")
    for key in ["A", "B"]:
        member.addItem(key, key)
    window = SimpleNamespace(kit=dict(parts=bodies, contacts=[]), member=member,
                             field=Q.QComboBox(), surfaces={}, review=None, original={})
    page = AssemblyPage(window)
    member.currentIndexChanged.connect(lambda *_: page.focus(member.currentData()))
    page.populate()
    page.search.setText("B")
    assert page.rows["A"].isHidden() and not page.rows["B"].isHidden()
    page.tree.setCurrentItem(page.rows["B"])
    assert member.currentData() == "B"
    page.reset()
    assert member.currentData() is None and not page.rows["A"].isHidden()
    loads = member_loads(x, bodies, np.ones_like(x), np.array([0, 1, 2]), (0., 0., 0.))
    window.review = dict(solved=False, cards={"A": dict(name="Test alloy")}, joints=[])
    page.populate(loads)
    page.tree.setCurrentItem(page.rows["A"])
    assert "Fixed nodes   3" in page.detail.toPlainText()
    assert "Applied loads [N]   4, 4, 4" in page.detail.toPlainText()
    page.close()
    app.processEvents()
