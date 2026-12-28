import json
from queue import Queue
from unittest.mock import patch
import pytest
from anvil.cli import main
from anvil.prestressed_archives import read_prestressed_run
from anvil.solid_jobs import solid_worker
from prestressed_test_support import extract_prestressed

pytest.importorskip("scipy")


def test_request_input_export_inspect_and_existing_preload(tmp_path, capsys):
    folder = extract_prestressed(tmp_path)
    loaded = read_prestressed_run(folder)
    path = tmp_path / "request.json"
    source = loaded["preload"]["directory"]
    assert (
        main(
            [
                "prestressed-modal-request",
                str(source),
                "--density",
                "2700",
                "--modes",
                "4",
                "--output",
                str(path),
            ]
        )
        == 0
    )
    assert len(json.loads(capsys.readouterr().out)["source_manifest_sha256"]) == 64
    assert (
        main(
            ["export-prestressed-input", str(path), "--output", str(tmp_path / "input")]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["native_solver_executed"] is False
    assert main(["inspect-prestressed-run", str(folder)]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "prestressed_checks_passed"
    with patch(
        "anvil.prestressed_cli.solve_prestressed_modal", return_value=folder
    ) as run:
        assert (
            main(
                [
                    "run-prestressed-modal",
                    str(path),
                    "--preload",
                    str(source),
                    "--executable",
                    "chosen-ccx",
                ]
            )
            == 0
        )
        assert run.call_args.kwargs["preload_directory"] == source
    capsys.readouterr()
    assert main(["schema", "prestressed-modal"]) == 0
    assert "preload" in json.loads(capsys.readouterr().out)["properties"]


def test_worker_checks_request_identity(tmp_path):
    folder = extract_prestressed(tmp_path)
    loaded = read_prestressed_run(folder)
    q = Queue()
    with patch(
        "anvil.prestressed_modal.solve_prestressed_modal", return_value=folder
    ) as run:
        solid_worker(
            q,
            "prestressed-modal",
            loaded["request"],
            tmp_path,
            {"executable": "chosen-ccx"},
        )
        _, path, value, error = q.get_nowait()
        assert path == folder and value["report"]["passed"] and error is None
        assert run.call_args.kwargs["executable"] == "chosen-ccx"
        other = loaded["request"].model_copy(update={"density_kg_m3": 9999})
        solid_worker(q, "prestressed-modal", other, tmp_path, {})
        _, path, value, error = q.get_nowait()
        assert path is None and value is None and "differs from" in str(error)
