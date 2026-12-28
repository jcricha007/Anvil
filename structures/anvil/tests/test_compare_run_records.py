import json
from unittest.mock import patch

from anvil.cli import main
from test_structural_run_record_cli import retained_manifest


def saved(root, path, record):
    folder = root / path
    folder.mkdir()
    (folder / "run.json").write_text(json.dumps(record), encoding="utf-8")
    return folder


def test_compare_reports_sorted_declared_differences_without_artifact_replay(tmp_path, capsys):
    left = retained_manifest()
    right = retained_manifest()
    left["files"].update({"old.json": "3" * 64, "common.json": "4" * 64})
    right["files"].update({"newZ.json": "5" * 64, "newA.json": "6" * 64, "common.json": "7" * 64})
    right["status"] = "failed"
    a, b = saved(tmp_path, "left", left), saved(tmp_path, "right", right)
    with patch("anvil.structural_project_cli.read_structural_project_run", side_effect=AssertionError):
        assert main(["compare-structural-run-records", str(a), str(b)]) == 0
    comparison = json.loads(capsys.readouterr().out)
    assert comparison["left_only"] == ["old.json"]
    assert comparison["right_only"] == ["newA.json", "newZ.json"]
    assert comparison["different_declared_digests"] == ["common.json"]
    assert comparison["declared_same_request"] is True
    assert comparison["left"]["status"] == "cancelled"
    assert comparison["right"]["status"] == "failed"
    assert comparison["artifact_checks"] == comparison["native_replay"] == "not_performed"


def test_compare_refuses_invalid_right_manifest(tmp_path, capsys):
    left = saved(tmp_path, "left", retained_manifest())
    right = saved(tmp_path, "right", retained_manifest() | {"request_sha256": "bad"})
    assert main(["compare-structural-run-records", str(left), str(right)]) == 2
    capture = capsys.readouterr()
    assert not capture.out
    assert "Retained run record refused" in capture.err

def test_brief_comparison_contains_counts_and_limits_without_raw_details(tmp_path, capsys):
    left = retained_manifest()
    right = retained_manifest() | {"request_sha256": "5" * 64, "status": "failed"}
    left["files"].update({"left-only.json": "3" * 64})
    right["files"].update({"right-only.json": "4" * 64, "request.json": "6" * 64})
    a, b = saved(tmp_path, "before", left), saved(tmp_path, "after", right)

    assert main(["compare-structural-run-records", str(a), str(b), "--brief"]) == 0
    capture = capsys.readouterr()
    assert capture.err == ""
    assert capture.out.splitlines() == [
        "Declared request: different",
        "Recorded status: cancelled -> failed",
        "Declared members: 1 left-only; 1 right-only; 1 with changed digests",
        "Archive members were not verified; no solver replay was performed.",
    ]


def test_brief_comparison_refuses_bad_manifest_without_partial_summary(tmp_path, capsys):
    a = saved(tmp_path, "before", retained_manifest())
    b = saved(tmp_path, "after", retained_manifest() | {"request_sha256": "bad"})
    assert main(["compare-structural-run-records", str(a), str(b), "--brief"]) == 2
    capture = capsys.readouterr()
    assert not capture.out
    assert "Retained run record refused" in capture.err
