import os
from types import SimpleNamespace
import numpy as np
import pytest

pytest.importorskip("scipy")
from anvil.fitted_equipment import MountGroup, apply, distribute, validate_review, Review
from anvil.fitted_study import prepare, study
from test_fitted_assembly import fixture, mesh
from test_fitted_equipment import LAYOUT, ITEM, MOUNT, settings


def test_parallel_springs_with_different_mesh_densities():
    # Both patch centroids are at the load point. Only total stiffness sets the share.
    p = np.array([[1., 0., 0.], [-1., 0., 0.], [0., 1., 0.], [0., -1., 0.]])
    group = np.vstack((p, p*.2, p*.5, p*.9))
    force = np.array([5., -2., 8.])
    loads = distribute(group, np.zeros(3), force, np.repeat([3./4, 1./12], [4, 12]))
    assert loads[:4].sum(axis=0) == pytest.approx(.75*force)
    assert loads[4:].sum(axis=0) == pytest.approx(.25*force)


def group():
    return MountGroup(patches=[dict(MOUNT, stiffness_n_m=1.e6),
                               dict(MOUNT, part="B", centre_mm=[3, 3, -3], stiffness_n_m=3.e6)])


def test_sharing_conserves_offset_wrench_and_replays(tmp_path, monkeypatch):
    kit = tmp_path/"kit"
    cfg = settings(fixture(kit, installation=LAYOUT), equipment=dict(mounts={ITEM: group()}))
    monkeypatch.setattr("anvil.fitted_study.generate", mesh)
    path, pin = prepare(kit, cfg, tmp_path/"out")
    result = study(path, solve_pin=pin)
    audit = result["preview"]["data"]["audit"]["sources"]["equipment"]
    item, = audit["applied"]
    assert audit["mass_kg"] == .04
    assert [r["part"] for r in item["attachments"]] == ["A", "B"]
    for key in ("force_n", "moment_nm"):
        assert np.sum([r[key] for r in item["attachments"]], axis=0) == pytest.approx(item[key])
    force = .04*np.array(cfg.gravity)
    assert item["force_n"] == pytest.approx(force)
    assert item["moment_nm"] == pytest.approx(np.cross(item["cg_m"], force))
    assert study(path)["report"] == result["report"]


def test_shared_mount_validation():
    x, cells, bodies = mesh()
    kit = dict(installation=LAYOUT, parts=bodies)
    shared = group()
    review = Review(mounts={ITEM: shared})
    setup = SimpleNamespace(equipment=review, gravity=(0, 0, -10), frame=(0, 0, 0), origin_m=(0, 0, 0))
    shared.patches[1].part = "unknown"
    with pytest.raises(ValueError, match="member"):
        validate_review(kit, review)
    shared.patches[1].part = "A"
    with pytest.raises(ValueError, match="Overlapping"):
        apply(kit, setup, x, cells, bodies, np.zeros_like(x))
    with pytest.raises(ValueError):
        shared.patches[0].stiffness_n_m = 0


@pytest.mark.skipif(os.getenv("ANVIL_QT_TEST") != "1", reason="requires Qt")
def test_shared_editor_round_trip():
    Q = pytest.importorskip("PySide6.QtWidgets")
    from anvil.fitted_equipment_ui import EquipmentPage
    app = Q.QApplication.instance() or Q.QApplication([])
    page = EquipmentPage(lambda *_: None)
    review = Review(mounts={ITEM: group()})
    kit = dict(parts=mesh()[2], installation=LAYOUT)
    page.populate(kit, SimpleNamespace(equipment=review))
    assert page.settings(kit) == review
    page.extra[ITEM].rows[0][3].setText("0")
    with pytest.raises(ValueError, match="stiffness"):
        page.settings(kit)
    page.close()
    app.processEvents()
