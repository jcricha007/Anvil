import hashlib
import json
from unittest.mock import patch

import pytest

from anvil.cli import main


def retained_manifest():
    return {
        "schema_version": "1.0", "kind": "structural_project_run",
        "status": "cancelled", "passed": False, "request_sha256": "1" * 64,
        "linked_artifacts": [], "oversize_artifacts": [],
        "files": {"request.json": "2" * 64}, "records": [],
        "error": "Cancelled before first coupon case.",
    }


def test_retained_run_record_distinguishes_manifest_from_real_replay(tmp_path, capsys):
    record = tmp_path / "run.json"
    record.write_text(json.dumps(retained_manifest()), encoding="utf-8")
    with patch("anvil.structural_project_cli.read_structural_project_run", side_effect=AssertionError):
        assert main(["inspect-structural-run-record", str(tmp_path)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["recorded_status"] == "cancelled"
    assert report["recorded_passed"] is False
    assert report["recorded_error"] == "Cancelled before first coupon case."
    assert report["declared_member_count"] == 1
    assert report["artifact_checks"] == report["native_replay"] == "not_performed"
    assert set(tmp_path.iterdir()) == {record}


@pytest.mark.parametrize("bad", [
    {"request_sha256": "not-a-digest"},
    {"passed": True},
    {"records": 9},
])
def test_retained_run_record_refuses_bad_metadata(tmp_path, capsys, bad):
    (tmp_path / "run.json").write_text(json.dumps(retained_manifest() | bad), encoding="utf-8")
    assert main(["inspect-structural-run-record", str(tmp_path)]) == 2
    output = capsys.readouterr()
    assert not output.out
    assert output.err.startswith("ANVIL:")

def test_retained_run_record_reports_and_checks_exact_written_bytes(tmp_path, capsys):
    data = retained_manifest()
    record = tmp_path / "run.json"
    original = json.dumps(data).encode("utf-8")
    record.write_bytes(original)
    pin = hashlib.sha256(original).hexdigest()
    command = ["inspect-structural-run-record", str(tmp_path)]

    assert main(command + ["--expected-record-sha256", pin]) == 0
    assert json.loads(capsys.readouterr().out)["record_sha256"] == pin

    reformatted = (json.dumps(data, indent=2) + "\r\n").encode("utf-8")
    assert json.loads(reformatted) == data
    record.write_bytes(reformatted)
    assert main(command + ["--expected-record-sha256", pin]) == 2
    refused = capsys.readouterr()
    assert refused.out == ""
    assert "does not match the expected SHA-256" in refused.err

    assert main(command) == 0
    assert json.loads(capsys.readouterr().out)["record_sha256"] == hashlib.sha256(reformatted).hexdigest()
    assert record.read_bytes() == reformatted


def test_retained_run_record_refuses_malformed_pin_before_reading(tmp_path, capsys):
    with patch("anvil.structural_project_cli._read_run_record", side_effect=AssertionError):
        assert main(["inspect-structural-run-record", str(tmp_path),
                     "--expected-record-sha256", "A" * 64]) == 2
    refused = capsys.readouterr()
    assert refused.out == ""
    assert "64 lowercase hex characters" in refused.err
