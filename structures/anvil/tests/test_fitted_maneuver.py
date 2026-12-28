"""Independent checks of installed load cases."""
import json
from types import SimpleNamespace

import numpy as np
import pytest

pytest.importorskip("scipy")
from anvil import fitted_study as study
from anvil.fitted_case import Setup, digest
from anvil.fitted_maneuver import STANDARD_G, budget, vertical_frame
from test_fitted_assembly import fixture, mesh


@pytest.mark.parametrize("factor", [-1., 0., 1., 2.5])
def test_vertical_maneuver_replaces_only_frame_z(factor):
    g = [.7, 0., -9.]
    frame = vertical_frame(g, [1., 2., 3.], factor)
    assert frame[:2] == (1., 2.)
    assert g[2]-frame[2] == pytest.approx(-factor*STANDARD_G)
    with pytest.raises(ValueError, match="finite"):
        vertical_frame(g, [1., np.nan, 3.], factor)


@pytest.mark.parametrize("order", ["C3D4", "C3D10"])
def test_independent_offset_moment_and_replay(tmp_path, monkeypatch, order):
    kit = tmp_path/"kit"
    config = fixture(kit).model_dump(mode="json")
    config.update(element_type=order, case_name="Pull-up", origin_m=[.7, .3, -.6],
                  frame=[1., 0., STANDARD_G], forces_n={"A": [2., 3., 1.]})
    monkeypatch.setattr(study, "generate", mesh)
    path, pin = study.prepare(kit, config, tmp_path/"result")
    preview = study.study(path)["preview"]
    data = preview["data"]
    assert data["setup"]["case_name"] == "Pull-up"
    summary = data["audit"]["sources"]["load_budget"]
    assert summary["effective_m_s2"] == pytest.approx([-1., 0., -2*STANDARD_G])
    grav, inertia, applied = summary["rows"]
    assert grav["force_n"] == pytest.approx([0., 0., -.0004*STANDARD_G])
    assert inertia["force_n"] == pytest.approx([-.0004, 0., -.0004*STANDARD_G])
    arm = np.subtract([.0025]*3, config["origin_m"])
    assert applied["moment_nm"] == pytest.approx(np.cross(arm, [2., 3., 1.]))
    assert max(summary["absolute_error"].values()) < 1.e-12
    applied["moment_nm"][0] += 1.
    preview["sha256"] = digest(data)
    (path/"preview.json").write_text(json.dumps(preview))
    with pytest.raises(ValueError, match="submitted loading"):
        study.study(path)
    del data["setup"]["case_name"], data["audit"]["sources"]["load_budget"]
    preview["sha256"] = digest(data)
    (path/"preview.json").write_text(json.dumps(preview))
    assert study.study(path)["preview"]["sha256"] != pin


def test_missing_moment_detected(tmp_path):
    setup = Setup(supports=[dict(part="A")], reviewed_step_sha256="1"*64)
    with pytest.raises(ValueError, match="moment_nm"):
        budget(setup, {"A": 1.}, {"A": np.array([1., 0., 0.])}, {},
               dict(force_n=setup.gravity, moment_nm=[0.]*3))


def test_changed_link_blocks_solve():
    import os
    if os.getenv("ANVIL_QT_TEST") != "1":
        pytest.skip("requires Qt")
    from anvil.fitted_ui import InstalledDialog
    errors = []
    parent = SimpleNamespace(value=lambda _: "active.step", _skyfall_design_bridge=SimpleNamespace(
        _pressure_candidate=lambda: dict(id="new")))
    window = SimpleNamespace(mode=None, parent=lambda: parent, inherited=SimpleNamespace(check=lambda _: None),
        linked_pressure=dict(id="earlier"), pressure=SimpleNamespace(isChecked=lambda: True),
        invalidate=lambda: errors.append("invalidated"), status=SimpleNamespace(setText=errors.append))
    InstalledDialog.start(window, dict(mode="solve"))
    assert errors[0] == "invalidated" and "run changed" in errors[1]
