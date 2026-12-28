import json
from pathlib import Path
from queue import Queue
from unittest.mock import patch
import pytest
from anvil.cli import main
from anvil.solid_jobs import solid_worker
from anvil.modal_study_archives import read_modal_study
from anvil.modal_studies import ModalStudyRequest
from modal_test_support import extract_study

pytest.importorskip("scipy")


def test_schema_template_inspect_and_export(tmp_path, capsys):
    assert main(["schema", "modal-study"]) == 0
    assert "guard_modes" in json.loads(capsys.readouterr().out)["properties"]
    target = tmp_path / "request.json"
    assert main(["modal-study-request", "--output", str(target), "--width", ".02"]) == 0
    capsys.readouterr()
    assert (
        ModalStudyRequest.model_validate_json(target.read_text()).geometry.width_m
        == 0.02
    )
    root = extract_study(tmp_path)
    assert main(["inspect-modal-study", str(root)]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "criteria_met"
    assert (
        main(["export-modal-study-csv", str(root), "--output", str(tmp_path / "csv")])
        == 0
    )
    assert Path(json.loads(capsys.readouterr().out)["directory"]).is_dir()


def test_worker_binds_submitted_request_and_forwards_cancel(tmp_path):
    root = extract_study(tmp_path)
    loaded = read_modal_study(root)
    q = Queue()
    token = object()
    with patch(
        "anvil.modal_studies.run_modal_study", return_value=(root, loaded["report"])
    ) as run:
        solid_worker(
            q,
            "modal-study",
            loaded["request"],
            tmp_path,
            {"executable": "chosen", "cancel_event": token},
        )
        action, path, value, error = q.get_nowait()
        assert (
            action == "modal-study"
            and path == root
            and error is None
            and value["results"]["criteria_met"]
        )
        assert run.call_args.kwargs == {"executable": "chosen", "cancel_event": token}
        request = loaded["request"].model_copy(update=dict(density_kg_m3=1000))
        solid_worker(q, "modal-study", request, tmp_path, {})
        _, path, value, error = q.get_nowait()
        assert path is None and value is None and "submitted request" in str(error)


def test_native_required_missing_runtime_is_failure(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ANVIL_CALCULIX_EXECUTABLE", str(tmp_path / "missing-ccx"))
    assert (
        main(
            [
                "acceptance-modal-studies",
                "--require-native",
                "--output",
                str(tmp_path / "runs"),
            ]
        )
        == 1
    )
    assert json.loads(capsys.readouterr().out)["status"] == "native_unavailable"
