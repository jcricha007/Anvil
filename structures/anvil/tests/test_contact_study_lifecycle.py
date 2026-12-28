from threading import Event
import json
import pytest
from anvil.contact import ContactRequest
from anvil.contact_studies import ContactStudy, run_contact_study
from anvil.mystran_native import NativeCheckError
from contact_test_support import box_mesh


def test_cancel_between_children_keeps_incomplete_evidence(tmp_path, monkeypatch):
    event = Event()
    calls = []

    def prepare(recipe, root, **kwargs):
        calls.append(recipe)
        return ContactRequest(recipe=recipe, left=box_mesh(), right=box_mesh(2))

    def solve(request, root, **kwargs):
        path = root / "contact-test"
        path.mkdir(parents=True)
        (path / "evidence.txt").write_text("cancel after first child")
        event.set()
        return path

    monkeypatch.setattr("anvil.contact_studies.prepare_contact", prepare)
    monkeypatch.setattr("anvil.contact_studies.solve_contact", solve)
    with pytest.raises(NativeCheckError, match="cancelled between"):
        run_contact_study(ContactStudy(), tmp_path, cancel_event=event)
    assert len(calls) == 1
    report = json.loads(next(tmp_path.glob("*/run.json")).read_text())
    assert report["status"] == "cancelled" and report["passed"] is False
    assert "solves/contact-test/evidence.txt" in report["files"]


def test_failed_mesh_is_not_a_completed_study(tmp_path, monkeypatch):
    def fail(*args, **kwargs):
        raise RuntimeError("mesh rejected")

    monkeypatch.setattr("anvil.contact_studies.prepare_contact", fail)
    with pytest.raises(NativeCheckError, match="mesh rejected"):
        run_contact_study(ContactStudy(), tmp_path)
    report = json.loads(next(tmp_path.glob("*/run.json")).read_text())
    assert report["status"] == "failed" and report["records"] == {
        "mesh": [],
        "penalty": [],
    }
