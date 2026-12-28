import json
from types import SimpleNamespace
from unittest.mock import patch

from anvil.cli import main


def test_summary_replays_then_omits_details(capsys):
    rows = [{"case": "coupon", "factor": 1.0}, {"case": "coupon", "factor": 2.0}]
    checked = {
        "report": {"status": "project_checks_passed", "request_sha256": "1" * 64},
        "result": {"passed": True, "rows": rows, "convention": "fixture"},
        "project": SimpleNamespace(mesh_sha256="2" * 64),
    }
    with patch("anvil.structural_project_cli.read_structural_project_run", return_value=checked) as reader:
        assert main(["inspect-structural-project", "retained", "--summary-only"]) == 0
        summary = json.loads(capsys.readouterr().out)
        reader.assert_called_once()
        assert summary["row_count"] == 2
        assert summary["rows_omitted"] is True
        assert "rows" not in summary
        assert summary["convention"] == "fixture"
        assert summary["request_sha256"] == "1" * 64
        assert main(["inspect-structural-project", "retained"]) == 0
        full = json.loads(capsys.readouterr().out)
        assert full["rows"] == rows
        assert "rows_omitted" not in full
    assert checked["result"]["rows"] == rows


def test_summary_does_not_skip_replay_failure(capsys):
    from anvil.models import CaseError
    with patch("anvil.structural_project_cli.read_structural_project_run",
               side_effect=CaseError("fixture replay failed")):
        assert main(["inspect-structural-project", "retained", "--summary-only"]) == 2
    output = capsys.readouterr()
    assert not output.out
    assert "fixture replay failed" in output.err
