import json
from types import SimpleNamespace
from unittest.mock import patch

from anvil.cli import main


def test_filter_selects_only_exact_case_after_replay_and_preserves_order(capsys):
    rows = [{"case": "first", "factor": 1}, {"case": "first", "factor": 2},
            {"case": "second", "factor": 1}]
    archive = {
        "project": SimpleNamespace(mesh_sha256="1" * 64),
        "report": {"status": "project_checks_passed", "request_sha256": "2" * 64},
        "result": {"passed": True, "rows": rows},
    }
    args = ["inspect-structural-project", "archived"]
    with patch("anvil.structural_project_cli.read_structural_project_run", return_value=archive) as read:
        assert main([*args, "--case", "first"]) == 0
        summary = json.loads(capsys.readouterr().out)
        assert summary["selected_case"] == "first"
        assert summary["rows"] == rows[:2]
        read.assert_called_once()
        assert main([*args, "--case", "first", "--summary-only"]) == 0
        assert json.loads(capsys.readouterr().out)["row_count"] == 2
        assert main([*args, "--case", "First"]) == 2
        refused = capsys.readouterr()
        assert not refused.out
        assert "No case named" in refused.err
    assert len(archive["result"]["rows"]) == 3
