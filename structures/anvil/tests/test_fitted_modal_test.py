"""Correlate free decay and signed test modes without using the model to select frequencies."""
import numpy as np
import pytest

pytest.importorskip("scipy")
from anvil import fitted_modal_test as modal
from anvil.fitted_report import layers
from test_fitted_program import solved, run


def peaks(name, hz, damping):
    period = 1./(hz*np.sqrt(1-damping**2))
    return "".join(f"{name},{i*period},{2*np.exp(-2*np.pi*hz*damping*i*period)}\n" for i in range(6))


def records():
    return dict(source="calibration example", specimen="bench 1", fixture="B fixed", provenance="manufactured",
                count=3, prestress_factor=0., frequency_limit_pct=2., minimum_mac=.95,
                assumed_damping=.02, damping_limit=.002,
                peaks="mode,time_s,amplitude\n"+peaks("one", 150., .02),
                shapes="mode,sensor,member,x_mm,y_mm,z_mm,axis,ordinate\n"
                       "one,X,A,2,2,2,X,1\none,Y,A,2,2,2,Y,2\none,Z,A,2,2,2,Z,3\n")


def test_assignment_and_bounds(solved, monkeypatch):
    def eigen(view, cfg, progress, *, collect, prestress):
        for row in ([2, -1, 0], [-10, -20, -30], [3, 6, -5]):
            collect(np.tile(row, (len(view["x"]), 1)), 1., 1.)
        return dict(modes=[dict(frequency_hz=f, relative_motion={"A": 1.}) for f in [80., 151., 225.]])
    monkeypatch.setattr(modal.fitted_modes, "run", eigen)
    cfg = records()
    cfg["peaks"] += peaks("two", 80., .02)
    cfg["shapes"] += "two,Z,A,2,2,2,Z,0\ntwo,X,A,2,2,2,X,2\ntwo,Y,A,2,2,2,Y,-1\n"
    out = run(solved, "modal_test", **cfg)
    assert out["disposition"] == "software check only" and out["unmatched_modes"] == [3]
    a, b = out["pairs"]
    assert a["predicted_mode"] == 2 and b["predicted_mode"] == 1
    assert a["mac"] == pytest.approx(1.) and max(map(abs, a["shape_residual"].values())) < 1.e-12
    assert a["frequency_error_pct"] == pytest.approx(100./150.)
    assert b["damping_ratio"] == pytest.approx(.02) and a["within_bounds"] and b["within_bounds"]
    cfg.update(provenance="measured", frequency_limit_pct=.2)
    out = run(solved, "modal_test", **cfg)
    assert out["disposition"] == "review" and not out["pairs"][0]["within_bounds"]
    cfg.update(frequency_limit_pct=2., assumed_damping=.05)
    assert not run(solved, "modal_test", **cfg)["pairs"][1]["within_bounds"]


def test_live_interpolation_and_ambiguity(solved):
    cfg = records()
    out = run(solved, "modal_test", **cfg)
    assert len(out["mac_matrix"][0]) == 3
    assert layers(dict(study="modal_test", results=out))
    cfg["peaks"] += peaks("two", 90., .03)
    cfg["shapes"] += cfg["shapes"].split("\n", 1)[1].replace("one,", "two,")
    assert all(p["ambiguous"] and not p["within_bounds"] for p in run(solved, "modal_test", **cfg)["pairs"])


@pytest.mark.parametrize("bad", ["outside", "aliased", "labels", "zero", "nan", "blank", "sparse"])
def test_reject_unusable_signals(solved, bad):
    cfg = records()
    if bad == "outside":
        cfg["shapes"] = cfg["shapes"].replace("2,2,2", "20,2,2")
    if bad == "aliased":
        cfg["shapes"] = cfg["shapes"].replace(",Y,2\n", ",X,2\n")
    if bad == "labels":
        cfg["peaks"] = cfg["peaks"].replace("one,", "other,")
    if bad == "zero":
        cfg["shapes"] = cfg["shapes"].replace("X,1\n", "X,0\n").replace("Y,2\n", "Y,0\n").replace("Z,3\n", "Z,0\n")
    if bad == "nan":
        cfg["shapes"] = cfg["shapes"].replace("X,1\n", "X,nan\n")
    if bad == "blank":
        cfg["source"] = "  "
    if bad == "sparse":
        cfg["shapes"] = cfg["shapes"].rsplit("\n", 2)[0]
    with pytest.raises(ValueError):
        run(solved, "modal_test", **cfg)


@pytest.mark.parametrize("times, values", [([0,1,2],[5,4,3]), ([0,1,1,2],[6,5,4,3]),
    ([0,1,2,4],[6,5,4,3]), ([0,1,2,3],[6,5,4,-3]), ([0,1,2,3],[1,2,3,4]), ([0,1,2,3],[8,7,2,1])])
def test_bad_decay(times, values):
    with pytest.raises(ValueError):
        modal.decay(list(zip(times, values)))
