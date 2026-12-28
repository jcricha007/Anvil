"""Installed studies run on the same solved two-solid HELIX fixture."""
import json
import numpy as np
import pytest

pytest.importorskip("scipy")
from anvil import fitted_study as study
from anvil.fitted_adaptive import diagnose
from anvil.fitted_case import digest
from anvil.fitted_clamp import ClampTrial, law
from anvil.fitted_routes import loss_paths, intersects
from anvil.fitted_worker import execute
from test_fitted_assembly import fixture, mesh


@pytest.fixture
def solved(tmp_path, monkeypatch):
    kit = tmp_path/"kit"
    cfg = fixture(kit)
    cfg.forces_n = {"A": [1., 0., -2.]}
    monkeypatch.setattr(study, "generate", mesh)
    path, pin = study.prepare(kit, cfg, tmp_path/"out")
    study.study(path, solve_pin=pin)
    return dict(mode="program", directory=str(path), pin=pin,
                report=digest(json.loads((path/"solution"/"report.json").read_bytes())))


def run(solved, key, **settings):
    r = execute(dict(solved, study=key, inputs=settings), lambda *_: None)["program"]
    assert digest(r["data"]) == r["sha256"]
    return r["data"]["results"]


def test_peak_shift_blocks_stable_classification():
    rows = [dict(region_cells=30+i, median_edge_mm=4-i, min_mean_ratio=.2,
                 volume_m3=2., point_displacement_m=[.1, 0., 0.], peak_pa=10.,
                 rms_pa=8., p95_pa=9., peak_centre_mm=[1., 2., 3.]) for i in range(3)]
    assert diagnose(rows, .05)["local_status"] == "stable"
    rows[-1]["peak_centre_mm"][1] = 12.
    assert diagnose(rows, .05)["local_status"] == "review"
    rows[-1]["peak_centre_mm"][1] = 2.
    rows[1]["p95_pa"] = 7.
    assert diagnose(rows, .05)["local_status"] == "review"


PARAM = dict(joint="A|B", normal_b_to_a=[0., 0., 1.], preload_n=10., friction=.2,
             normal_n_m=1.e6, shear_n_m=1.e6, increments=5)


def test_open_slip_and_unload():
    p = ClampTrial(**PARAM)
    slip = np.zeros((1, 3))

    def state(x, z):
        return law(np.array([[x, 0., z]]), slip, np.array([0., 0., 1.]), np.ones(1), p)

    t, slip, pressure, sliding = state(4.e-6, 0.)
    assert sliding[0] and pressure[0] == 10 and t[0, 0] == pytest.approx(2.)
    assert slip[0, 0] == pytest.approx(2.e-6)
    assert state(3.e-6, 0.)[0][0, 0] == pytest.approx(1.)
    t, _, pressure, sliding = state(9.e-6, 2.e-5)
    assert not sliding[0] and not pressure[0] and t[0] == pytest.approx([0., 0., 10.])


def test_clamp_changes_motion_and_preserves_replay(solved):
    r = run(solved, "clamp", **PARAM)
    assert len(r["history"]) == 5 and r["relative_residual"] < 1.e-7
    assert r["peak_motion_mm"] < r["initial_motion_mm"]
    assert run(solved, "clamp", **PARAM) == r
    with pytest.raises(ValueError):
        run(solved, "clamp", **dict(PARAM, normal_b_to_a=[0.]*3))
    with pytest.raises(ValueError, match="Solution changed"):
        run(dict(solved, report="a"*64), "clamp", **PARAM)


def test_parallel_joints_and_link_through_cut():
    groups = [dict(label="root", a="A", b="B"), dict(label="parallel", a="A", b="B"),
              dict(label="bolt", members={"B": {}, "C": {}, "D": {}})]
    result = loss_paths("ABCD", groups, {"A"})
    assert {r["name"]: r["affected"] for r in result} == {"A": 3, "B": 2, "bolt": 2}
    a = np.array([[-2., 0., 0.], [-2., 2., 0.], [0., 1., 0.]])
    assert intersects(a, a+[4., 0., 0.], [-1]*3, [1]*3).tolist() == [True, False, True]


def test_route_overlap(solved):
    box = dict(name="Opening", skin="A", minimum_mm=[-1.]*3, maximum_mm=[1.]*3)
    r = run(solved, "routes", boxes=[box])
    assert r["conflicts"][0]["joint"] == "A|B"
    assert r["single_losses"][0]["affected"] == 1
    with pytest.raises(ValueError):
        run(solved, "routes", boxes=[box, box])
