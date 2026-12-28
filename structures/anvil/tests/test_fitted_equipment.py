"""HELIX equipment is a static load at its installed CG, never a structural solid."""
import json
import os

import numpy as np
import pytest

pytest.importorskip("scipy")
from anvil import fitted_study as study
from anvil.fitted_case import Setup, digest, read_kit
from anvil.fitted_equipment import OTHER, distribute, inventory
from test_fitted_assembly import fixture, mesh

ITEM = "Avionics.Flight"
POINT = dict(name=ITEM, mass_kg=.04, cg_m=[.018, .005, .034])
CUT = dict(name="Hatch.Service", skin="Fuselage.Skin")
LAYOUT = dict(layout_sha256="f"*64, equipment=[POINT], excluded_cuts=[])
MOUNT = dict(part="A", centre_mm=[3., 3., 3.], radius_mm=9.)
EXTRA = dict(kg=.3, cg_mm=[0, 0, 20])


def settings(base, **values):
    return Setup.model_validate(dict(base.model_dump(), **values))


@pytest.mark.parametrize("order", ["C3D4", "C3D10"])
def test_equipment_moment_reaction_reopen(tmp_path, monkeypatch, order):
    kit = tmp_path/"kit"
    case = fixture(kit, installation=LAYOUT, other=EXTRA)
    monkeypatch.setattr(study, "generate", mesh)
    with pytest.raises(ValueError, match="Review each"):
        study.prepare(kit, case, tmp_path/"runs")
    case = settings(case, equipment=dict(mounts={ITEM: MOUNT, OTHER: None}), element_type=order,
                    frame=(2., 0., 1.), origin_m=(.04, .01, -.03))
    path, pin = study.prepare(kit, case, tmp_path/"runs")
    value = study.study(path, solve_pin=pin)
    sources = value["preview"]["data"]["audit"]["sources"]
    audit = sources["equipment"]
    assert audit["excluded"] == [dict(name=OTHER, mass_kg=.3, cg_m=[0., 0., .02])]
    assert sources["loaded_mass_kg"] == pytest.approx(.04+.0004)
    item, = audit["applied"]
    force = np.subtract(case.gravity, case.frame)*.04
    assert item["nodes"] == (4 if order == "C3D4" else 10)
    assert item["force_n"] == pytest.approx(force)
    assert item["moment_nm"] == pytest.approx(np.cross(np.subtract(POINT["cg_m"], case.origin_m), force))
    assert value["report"]["reaction"]["force_n"] == pytest.approx(-force*(.0404/.04), abs=1.e-9)
    assert max(value["report"]["relative_errors"].values()) < 1.e-8
    assert study.study(path)["report"] == value["report"]
    # A changed receiving member cannot reuse a reviewed load audit.
    record = json.loads((path/"preview.json").read_bytes())
    record["data"]["setup"]["equipment"]["mounts"][ITEM]["part"] = "B"
    record["sha256"] = digest(record["data"])
    (path/"preview.json").write_text(json.dumps(record))
    with pytest.raises(ValueError, match="no longer matches"):
        study.study(path)


def test_equipment_review_required_before_meshing(tmp_path, monkeypatch):
    kit = tmp_path/"kit"
    base = fixture(kit, installation=LAYOUT, other=EXTRA)
    monkeypatch.setattr(study, "generate", lambda *args: pytest.fail("Unexpected meshing"))
    for mounts in ({ITEM: MOUNT}, {ITEM: None, OTHER: None, "invalid": None},
                   {ITEM: dict(MOUNT, part="missing"), OTHER: None}):
        with pytest.raises(ValueError, match="mount"):
            study.prepare(kit, settings(base, equipment=dict(mounts=mounts)), tmp_path/"runs")


def test_equipment_only_old_plan_requires_decision(tmp_path, monkeypatch):
    kit = tmp_path/"kit"
    base = fixture(kit, other=EXTRA)
    monkeypatch.setattr(study, "generate", mesh)
    with pytest.raises(ValueError, match="Review each"):
        study.prepare(kit, base, tmp_path/"runs")
    updated = settings(base, equipment=dict(mounts={OTHER: MOUNT}))
    path, _ = study.prepare(kit, updated, tmp_path/"runs")
    assert study.study(path)["applied"].sum(axis=0)[2] == pytest.approx(-.3004*9.80665)


def test_legacy_preview_keeps_original_structural_mass(tmp_path, monkeypatch):
    kit = tmp_path/"kit"
    base = fixture(kit, other=EXTRA)
    monkeypatch.setattr(study, "generate", mesh)
    updated = settings(base, equipment=dict(mounts={OTHER: None}))
    path, _ = study.prepare(kit, updated, tmp_path/"runs")
    # Earlier previews omitted the equipment decision and counted only solid mass.
    preview = json.loads((path/"preview.json").read_bytes())
    preview["data"]["setup"].pop("equipment")
    sources = preview["data"]["audit"]["sources"]
    sources.pop("equipment")
    sources.pop("loaded_mass_kg")
    preview["sha256"] = digest(preview["data"])
    (path/"preview.json").write_text(json.dumps(preview))
    assert study.study(path)["applied"].sum(axis=0)[2] == pytest.approx(-.0004*9.80665)


def test_installation_cut_acknowledgement(tmp_path):
    kit = tmp_path/"kit"
    fixture(kit, installation=dict(LAYOUT, equipment=[], excluded_cuts=[CUT]))
    # Exercise cut identity checks without altering a pinned kit.
    with pytest.raises(ValueError, match="unmatched skin"):
        read_kit(kit)
    path = dict(version=2, installation=dict(LAYOUT, excluded_cuts=[CUT]))
    installation = inventory(path, {}, [dict(name="Fuselage.Skin", role="skin")])
    from anvil.fitted_equipment import Review, validate_review
    reviewed = dict(installation=installation, parts=[dict(name="Fuselage.Skin")])
    with pytest.raises(ValueError, match="omitted"):
        validate_review(reviewed, Review(mounts={ITEM: None}))
    validate_review(reviewed, Review(mounts={ITEM: None}, nominal_skins=True))


def test_duplicate_invalid_or_unsupported_inventory():
    for layout in (dict(LAYOUT, equipment=[POINT, dict(POINT, name="Battery.flight")]),
                   dict(LAYOUT, equipment=[dict(POINT, mass_kg=-2)]),
                   dict(LAYOUT, equipment=[dict(POINT, mass_kg=True)]),
                   dict(LAYOUT, equipment=[dict(POINT, cg_m=[np.inf, 1, 0])])):
        with pytest.raises(ValueError):
            inventory(dict(version=2, installation=layout), {}, [])
    for path in (dict(version=1, installation=LAYOUT), dict(version=2), dict(version=3)):
        with pytest.raises(ValueError):
            inventory(path, {}, [])


def test_mount_geometry_and_planar_patch():
    force = np.array([.2, -2., 4.])
    cg = np.array([.3, .04, .075])
    q = np.array([[0., 0., 0.], [.05, 0., 0.], [0., .1, 0.]])
    loads = distribute(q, cg, force)
    assert loads.sum(axis=0) == pytest.approx(force)
    assert np.cross(q, loads).sum(axis=0) == pytest.approx(np.cross(cg, force))
    for points in (q[:2], q*[1, 0, 0]):
        with pytest.raises(ValueError, match="mount"):
            distribute(points, cg, force)


@pytest.mark.skipif(os.getenv("ANVIL_QT_TEST") != "1", reason="requires Qt")
def test_equipment_ui_decisions_restore_reset_and_material_fill(monkeypatch):
    from types import SimpleNamespace
    Q = pytest.importorskip("PySide6.QtWidgets")
    pytest.importorskip("pyvistaqt")
    from anvil.fitted_equipment_ui import EquipmentPage
    from anvil.fitted_ui import InstalledDialog, _row
    app = Q.QApplication.instance() or Q.QApplication([])
    changed = []
    page = EquipmentPage(lambda *_: changed.append(True))
    parts = [dict(name="A", role="skin"), dict(name="Fuselage.Skin", role="skin")]
    kit = dict(parts=parts, installation=dict(equipment=[POINT], excluded_cuts=[CUT]))
    page.populate(kit, None)
    with pytest.raises(ValueError, match="mount"):
        page.settings(kit)
    choice, centre, radius, _ = page.rows[ITEM]
    choice.setCurrentText("A")
    radius.setText("9")
    centre.setText("3, 3, 3")
    with pytest.raises(ValueError, match="omitted"):
        page.settings(kit)
    page.nominal.setChecked(True)
    reviewed = page.settings(kit)
    assert reviewed.mounts[ITEM].model_dump(mode="json") == MOUNT
    page.populate(kit, SimpleNamespace(equipment=reviewed))
    assert page.settings(kit) == reviewed
    page.rows[ITEM][0].setCurrentIndex(1)
    assert page.settings(kit).mounts[ITEM] is None and changed
    empty = dict(installation=dict(equipment=[], excluded_cuts=[]))
    page.populate(empty, None)
    assert page.settings(empty) is None and not page.rows and page.nominal.isHidden()

    table, status = Q.QTableWidget(0, 6), Q.QLabel()
    ref = dict(id="test", revision=1, digest="sha256:"+"f"*64)
    card = dict(name="Material", density_kg_m3=1200, foundry=dict(ref=ref))
    materials = dict.fromkeys("ABCDE", card)
    materials["C"] = dict(card, foundry=dict(ref=dict(ref, revision=2)))
    for name in materials:
        _row(table, [name, "Material", None, None, "1200", "1, 2, 3"], 1)
    table.item(0, 2).setText("70")
    table.item(0, 3).setText("0.3")
    table.item(3, 2).setText("50")
    table.item(4, 4).setText("2350")
    table.setCurrentCell(0, 2)
    dialog = SimpleNamespace(cards=table, original=materials, status=status)
    monkeypatch.setattr(Q.QMessageBox, "question", lambda *_: Q.QMessageBox.No)
    InstalledDialog.fill_stiffness(dialog)
    assert not table.item(1, 2).text()
    monkeypatch.setattr(Q.QMessageBox, "question", lambda *_: Q.QMessageBox.Yes)
    InstalledDialog.fill_stiffness(dialog)
    assert [table.item(i, 2).text() for i in range(5)] == ["70", "70", "", "50", ""]
    assert [table.item(i, 3).text() for i in range(5)] == ["0.3", "0.3", "", "", ""]
    assert table.item(1, 5).text() == "1, 2, 3"
    page.close()
    app.processEvents()
