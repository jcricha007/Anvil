import copy
import json
from pathlib import Path
from unittest.mock import patch

from anvil.cli import main

EXAMPLE = Path(__file__).parents[1] / "examples" / "structural-project.json"


def test_compares_actual_saved_requests_and_rejects_bad_input(tmp_path, capsys):
    a = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    b = copy.deepcopy(a)
    renamed = b["cases"][0]["name"]
    changed = b["cases"][1]["name"]
    b["cases"][0]["name"] = "Renamed"
    b["cases"][1]["factors"] = [0.75]
    left, right = tmp_path / "a.json", tmp_path / "b.json"
    left.write_text(json.dumps(a), encoding="utf-8")
    right.write_text(json.dumps(b), encoding="utf-8")
    with patch("anvil.structural_project_cli.run_structural_project", side_effect=AssertionError):
        assert main(["compare-structural-requests", str(left), str(right)]) == 0
        compared = json.loads(capsys.readouterr().out)
        assert compared["same_request"] is False
        assert compared["same_mesh"] is True
        assert compared["left_only_cases"] == [renamed]
        assert compared["right_only_cases"] == ["Renamed"]
        assert compared["changed_case_definitions"] == [changed]
        assert compared["same_case_order"] is False
        assert compared["native_solver_executed"] is False
        b["mesh_sha256"] = "0" * 64
        right.write_text(json.dumps(b), encoding="utf-8")
        assert main(["compare-structural-requests", str(left), str(right)]) == 2
        failed = capsys.readouterr()
        assert not failed.out
        assert "Project mesh changed" in failed.err
