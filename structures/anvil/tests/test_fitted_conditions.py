import numpy as np
import pytest
pytest.importorskip("scipy")

from anvil.fitted_case import Setup, read_kit, materials
from anvil.fitted_conditions import integrals, inertia
from anvil.fitted_links import joints
from anvil.fitted_quadratic import upgrade
from anvil.fitted_study import prepare, study
from anvil.fitted_verification import inspect
from test_shared_mounts import fixture, mesh, settings, group, LAYOUT, ITEM


def load(kind="Propulsion"):
    return dict(kind=kind, part="B", centre_mm=[0., 0., -1.], radius_mm=15.,
                force_n=[-5., 0., 1.], moment_nm=[.1, .2, .3])


@pytest.mark.parametrize("order", ["C3D4", "C3D10"])
def test_exact_integrals_for_linear_acceleration(tmp_path, order):
    p = tmp_path/"kit"
    cfg = fixture(p)
    x, t, b = mesh()
    if order == "C3D10":
        x, t, b = upgrade(x, t, b)
    m, q = integrals(x, t, b, materials(read_kit(p), cfg))
    total, cg, tensor = inertia(x, m, q)
    assert total == pytest.approx(.0004)
    assert cg == pytest.approx([.0025, .0025, 0.])
    # For either tetrahedron E[x^2] = h^2/10, E[xy] = h^2/20.
    assert tensor[0, 0] == pytest.approx(total*.01**2*(2/10-1/16))
    assert tensor[0, 1] == pytest.approx(total*.01**2*(1/16-1/20))


@pytest.mark.parametrize("order", ["C3D4", "C3D10"])
def test_patch_with_offset_and_torque(tmp_path, monkeypatch, order):
    root = tmp_path/"kit"
    cfg = settings(fixture(root), supports=[dict(part="A")], gravity=[0.]*3,
                   element_type=order, events=[load(), load("Gear")])
    monkeypatch.setattr("anvil.fitted_study.generate", mesh)
    path, pin = prepare(root, cfg, tmp_path/"out")
    v = study(path, solve_pin=pin)
    assert v["report"]["reaction"]["force_n"] == pytest.approx([10., 0., -2.])
    assert v["report"]["reaction"]["moment_nm"] == pytest.approx([-.2, -.41, -.6])
    assert study(path)["report"] == v["report"]


@pytest.mark.parametrize("order", ["C3D4", "C3D10"])
@pytest.mark.parametrize("mounted", [False, True])
def test_six_axis_no_reaction(tmp_path, monkeypatch, order, mounted):
    root = tmp_path/"kit"
    base = fixture(root, installation=LAYOUT if mounted else None)
    cfg = settings(base, free_flight=True, supports=[], events=[load("Launch")], element_type=order,
                   interfaces=dict(flexible_mounts=mounted),
                   equipment=dict(mounts={ITEM: group()}) if mounted else None)
    monkeypatch.setattr("anvil.fitted_study.generate", mesh)
    path, pin = prepare(root, cfg, tmp_path/"out")
    v = study(path, solve_pin=pin, include_operators=True)
    data = v["preview"]["data"]
    relief = data["audit"]["sources"]["relief"]
    assert relief["mass_kg"] == pytest.approx(.0404 if mounted else .0004)
    assert relief["acceleration_m_s2"][0] == pytest.approx(-5./relief["mass_kg"])
    assert np.linalg.norm(relief["angular_rad_s2"]) > 0
    assert len(v["fixed"]) == 0
    for k in ("force_n", "moment_nm"):
        assert v["report"]["reaction"][k] == [0.]*3
        assert np.linalg.norm(v["report"]["applied"][k]) < 1.e-8
    assert inspect(v)["relative_energy_error"] < 1.e-6
    assert study(path)["report"] == v["report"]
    m, q = integrals(v["x"], v["cells"], data["bodies"], v["operators"][0])
    assert np.linalg.norm(m@v["u"]) < 1.e-10
    assert np.linalg.norm(np.cross(q, v["u"]).sum(axis=0)) < 1.e-10


def test_invalid_mixed_conditions_and_rigid_fall(tmp_path, monkeypatch):
    root = tmp_path/"kit"
    cfg = fixture(root)
    for values in [dict(supports=[]), dict(free_flight=True), dict(free_flight=True, supports=[], frame=[1., 0., 0.])]:
        with pytest.raises(ValueError):
            settings(cfg, **values)
    free = settings(cfg, free_flight=True, supports=[])
    monkeypatch.setattr("anvil.fitted_study.generate", mesh)
    with pytest.raises(ValueError, match="deforming load"):
        prepare(root, free, tmp_path/"out")
    kit = read_kit(root)
    kit["contacts"][0]["method"] = "Unattached"
    x, t, bodies = mesh()
    with pytest.raises(ValueError, match="Disconnected"):
        joints(x, bodies, kit, free, cells=t)
    with pytest.raises(ValueError, match="surface nodes"):
        prepare(root, settings(cfg, events=[dict(load(), radius_mm=.01)]), tmp_path/"out")


def test_individual_support_reaction_and_overlap(tmp_path, monkeypatch):
    cfg = settings(fixture(tmp_path/"kit"), resolve_supports=True)
    monkeypatch.setattr("anvil.fitted_study.generate", mesh)
    path, pin = prepare(tmp_path/"kit", cfg, tmp_path/"runs")
    report = study(path, solve_pin=pin)["report"]
    support, = report["supports"]
    assert support["part"] == "B" and support["force_n"] == pytest.approx(report["reaction"]["force_n"])
    with pytest.raises(ValueError, match="Overlapping supports"):
        prepare(tmp_path/"kit", settings(cfg, supports=cfg.supports*2), tmp_path/"runs")


def test_free_reference_cannot_drift(tmp_path):
    from anvil.fitted_conditions import verify_reference
    cfg = fixture(tmp_path/"kit")
    cards = materials(read_kit(tmp_path/"kit"), cfg)
    x, t, bodies = mesh()
    for rigid in (np.ones_like(x), np.cross(x, [1., 0., 0.])):
        with pytest.raises(ValueError, match="rigid-body"):
            verify_reference(x, t, bodies, cards, rigid)
