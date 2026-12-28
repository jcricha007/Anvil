from types import SimpleNamespace

import pytest

from anvil.coreweave_analysis import save, receipt, compare
from anvil.coreweave_verification import specimen, request
from oxcart_coreweave.candidate_transfer import propose, apply
from oxcart_coreweave.geometry_project import decode_project, encode_project, initial_ids
from oxcart_coreweave.panel_study import build
from oxcart_coreweave.workspace import snapshot


def design():
    project = decode_project(specimen())
    for value in project.layups.values():
        value["plies"] = [dict(p, thickness_mm=.125) for p in value["plies"]*2]
    project.identities = initial_ids(project.preview, project.zones, project.layups)
    return encode_project(project)


@pytest.mark.parametrize("pressure", [True, False], ids=["pressure", "extension"])
def test_preview_apply_replay_and_undo(tmp_path, pressure):
    raw = design()
    project = decode_project(raw)
    base = tmp_path/"baseline"
    revised = tmp_path/"candidate"
    load = request(0) if pressure else build(
        project, ["A", "B"], "tension", "4 2", "0.00002", "0 0 0", "0")
    save(raw, load, base)
    record = receipt(base)
    cases = [dict(id="tension", stress_mpa=[30, -5, 3])]
    plan = propose(raw, "A", record, load, cases, "Synthetic")
    assert len(plan.angles) == 8 and plan.after != raw
    assert plan.angles == plan.angles[::-1]
    assert decode_project(plan.after).identities == project.identities
    assert decode_project(plan.after).layups["B"] == project.layups["B"]
    app = SimpleNamespace(**vars(project), active_zone="B", dirty=False,
                          update_layup_summary=lambda: None, redraw=lambda: None,
                          notice=SimpleNamespace(set=lambda _: None))
    with pytest.raises(ValueError, match="changed"):
        apply(app, plan, base)
    assert snapshot(app) == raw
    app.active_zone = "A"
    apply(app, plan, base)
    assert app.dirty and snapshot(app) == plan.after
    save(plan.after, app.workspace_change.request, revised)
    assert receipt(revised)["request"] == record["request"]
    assert receipt(revised)["project"] != record["project"]
    assert "Matched" in compare([base, revised])[0]["comparison"]
    app.workspace_change.restore(app)
    assert not app.dirty and snapshot(app) == raw
    with pytest.raises(ValueError, match="baseline"):
        propose(raw, "A", record, request(1), cases, "Synthetic")
    with pytest.raises(ValueError, match="nonzero"):
        propose(raw, "A", record, load, [dict(id="bad", stress_mpa=[0, 0, 0])], "Synthetic")


def test_reject_incompatible_count(tmp_path):
    raw = specimen()
    base = tmp_path/"short"
    save(raw, request(0), base)
    with pytest.raises(ValueError, match="equal-thickness"):
        propose(raw, "A", receipt(base), request(0), [], "Synthetic")
