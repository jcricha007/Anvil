import json
from pathlib import Path
from unittest.mock import patch

from anvil.cli import main

EXAMPLE = Path(__file__).parents[1] / "examples" / "structural-project.json"


def test_describe_structural_request_only_reads_inputs(tmp_path, capsys):
    request = tmp_path / "request.json"
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    data["name"] = "coupon café"
    request.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    with patch("anvil.structural_project_cli.run_structural_project", side_effect=AssertionError):
        assert main(["describe-structural-request", str(request)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["project_name"] == "coupon café"
    assert report["planned_solve_count"] == 6
    assert report["mesh_sha256"] == data["mesh_sha256"]
    assert report["mesh"]["nodes"] == len(data["mesh"]["nodes"])
    assert len(report["request_sha256"]) == 64
    assert not report["native_solver_executed"]
    assert report["result_checks"] == "not_assessed"
    assert set(tmp_path.iterdir()) == {request}


def test_describe_structural_request_refuses_changed_mesh(tmp_path, capsys):
    request = tmp_path / "request.json"
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    data["mesh_sha256"] = "0" * 64
    request.write_text(json.dumps(data), encoding="utf-8")
    assert main(["describe-structural-request", str(request)]) == 2
    output = capsys.readouterr()
    assert not output.out
    assert "Project mesh changed" in output.err
