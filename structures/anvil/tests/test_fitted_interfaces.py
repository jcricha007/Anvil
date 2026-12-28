import numpy as np
import pytest
from types import SimpleNamespace

pytest.importorskip("scipy")
from anvil.fitted_study import prepare, study
from anvil.fitted_case import read_kit
from anvil.fitted_interfaces import ElasticMount, JointReview, paths, bore_screen
from anvil.fitted_links import joints
from anvil.fitted_verification import inspect
from test_shared_mounts import fixture, mesh, settings, ITEM, LAYOUT, group


@pytest.mark.parametrize("order", ["C3D4", "C3D10"])
def test_moving_supports_preserve_wrench_and_work(tmp_path, monkeypatch, order):
    kit = tmp_path/"kit"
    cfg = settings(fixture(kit, installation=LAYOUT), equipment=dict(mounts={ITEM: group()}),
                   element_type=order, interfaces={"flexible_mounts": True})
    monkeypatch.setattr("anvil.fitted_study.generate", mesh)
    path, pin = prepare(kit, cfg, tmp_path/"out")
    v = study(path, solve_pin=pin, include_operators=True)
    audit = v["preview"]["data"]["audit"]
    assert audit["load_paths"]["hops"] == {"A": 1, "B": 0}
    before, = audit["sources"]["equipment"]["applied"]
    after, = v["report"]["mount_reactions"]
    for key in ("force_n", "moment_nm"):
        assert np.sum([p[key] for p in after["attachments"]], axis=0) == pytest.approx(before[key])
    assert not np.allclose(before["attachments"][0]["force_n"], after["attachments"][0]["force_n"])
    assert v["report"]["connections"][0]["peak_bond_traction_pa"] > 0
    assert inspect(v)["relative_energy_error"] < 1.e-6
    assert study(path)["report"] == v["report"]
    links = v["operators"][1]
    mount, = links.bolts
    rigid = np.cross([.1, -.2, .7], v["x"])+.01
    assert isinstance(mount, ElasticMount)
    assert np.linalg.norm(mount.response(rigid)[1]) < 1.e-8


def test_root_stiffness_and_missing_mount(tmp_path):
    cfg = settings(fixture(tmp_path/"kit"), interfaces={"root_bond_pa": 2.e8})
    kit = read_kit(tmp_path/"kit")
    x, t, bodies = mesh()
    with pytest.raises(ValueError, match="wing-root"):
        joints(x, bodies, kit, cfg, cells=t)
    kit["contacts"][0]["kind"] = "Wing root"
    _, k, groups, _ = joints(x, bodies, kit, cfg, cells=t)
    assert sum(k) == pytest.approx(2.e8*50*.001/.1)
    cfg.interfaces.flexible_mounts = True
    with pytest.raises(ValueError, match="multi-patch"):
        joints(x, bodies, kit, cfg, cells=t)
    with pytest.raises(ValueError, match="bearing"):
        settings(cfg, interfaces=dict(preload_n=100))


def test_gap_and_clamp_budget():
    bolt = SimpleNamespace(members={"skin": dict(first=0, count=2)}, clearance_mm=.1,
        axis=np.array([0., 0., 1.]), radial=np.array([[1., 0., 0.], [-1., 0., 0.]]),
        area=np.array([1., 3.]), response=lambda u: (np.array([[-.0002, 0., 0.]]*2), None))
    row = bore_screen(bolt, None, {"skin": dict(force_n=[30., 40., -10.])},
                      JointReview(preload_n=100., friction=.2))["skin"]
    assert row["peak_closure_mm"] == pytest.approx(.2)
    assert row["fraction_closing_gap"] == .25
    assert row["slip_demand_excess_n"] == 32.


def test_service_proximity_and_weak_joint():
    x, t, bodies = mesh()
    bodies.append(dict(name="H", role="hatch", start=0, end=4))
    kit = dict(service=[dict(name="H", skin="A"), dict(name="opening", skin="A")])
    review = paths(kit, bodies, [dict(a="A", b="B", kind="adhesive", label="AB")],
                   [x[:2]], [SimpleNamespace(part="A")], JointReview(), x)
    assert review["nearby_hatches"][0]["distance_mm"] == 0.
    assert "B" in review["check_restraint"]
    assert review["review_openings"] == ["opening"]
