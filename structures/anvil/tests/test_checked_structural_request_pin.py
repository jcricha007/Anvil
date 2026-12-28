from types import SimpleNamespace
from unittest.mock import patch
import json

from anvil.cli import main


def test_uses_identity_from_checked_archive_reader(capsys):
    request_digest = "1" * 64
    checked = {
        "report": {"status": "project_checks_passed", "request_sha256": request_digest},
        "result": {"passed": True, "rows": []},
        "project": SimpleNamespace(mesh_sha256="2" * 64),
    }
    with patch("anvil.structural_project_cli.read_structural_project_run", return_value=checked):
        assert main(["inspect-structural-project", "recorded"]) == 0
        unpinned = json.loads(capsys.readouterr().out)
        assert unpinned["expected_request_match"] is None
        assert unpinned["request_sha256"] == request_digest
        assert unpinned["mesh_sha256"] == "2" * 64
        assert main(["inspect-structural-project", "recorded",
                     "--expected-request-sha256", request_digest]) == 0
        assert json.loads(capsys.readouterr().out)["expected_request_match"] is True
        assert main(["inspect-structural-project", "recorded",
                     "--expected-request-sha256", "3" * 64]) == 2
        failed = capsys.readouterr()
        assert not failed.out
        assert "different request" in failed.err


def test_rejects_malformed_digest_before_reading_archive(capsys):
    with patch("anvil.structural_project_cli.read_structural_project_run") as reader:
        assert main(["inspect-structural-project", "recorded",
                     "--expected-request-sha256", "not-a-hash"]) == 2
        reader.assert_not_called()
    assert "64 lowercase hex characters" in capsys.readouterr().err
