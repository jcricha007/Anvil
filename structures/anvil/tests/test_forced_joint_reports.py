"""Report presentation and replay safeguards; synthetic evidence is not native qualification."""
import json
from copy import deepcopy
from pathlib import Path

import pytest

from anvil import forced_joint_studies as study
from anvil.forced_joint_reports import export_forced_joint_report
from test_forced_joint_studies import fake_native, plan, reseal


@pytest.mark.parametrize("profile,passed", [(None, True), ("coarse", True), ("modes", False), ("zero", True)])
def test_report_contains_all_evidence(plan, tmp_path, monkeypatch, profile, passed):
    profiles = {
        "coarse": lambda t, r: 1e-5 if len(r.load_factors) == 3 else 2e-5,
        "modes": lambda t, r: r.modes * 1e-5,
        "zero": lambda t, r: 0.0,
    }
    fake_native(monkeypatch, profile=profiles.get(profile))
    root = study.run_forced_joint_study(plan, tmp_path / "runs")
    loaded = study.read_forced_joint_study(root)
    first = export_forced_joint_report(root, tmp_path / "first.md", expected_report=loaded["report"])
    second = export_forced_joint_report(root, tmp_path / "second.md")
    assert first.read_bytes() == second.read_bytes()
    text = first.read_text(encoding="utf-8")
    assert f"Final 2x2 corner: {'PASS' if passed else 'FAIL'}" in text
    assert text.count("Required acceptance edge:") == 4
    assert text.count("Diagnostic edge:") == 8
    assert text.count("Child request SHA-256:") == 9
    assert text.count("- Coincident displacement components:") == 12
    assert text.count("- Coincident stress components:") == 12
    assert text.count("- Sampled displacement peak:") == 12
    assert text.count("- Sampled IP von Mises peak:") == 12
    assert loaded["report"]["request_sha256"] in text
    assert "a" * 64 in text
    for row in loaded["result"]["rows"]:
        assert row["request_sha256"] in text and row["run_directory"] in text
    assert loaded["result"]["scope"] in text
    assert "does not run a new solver" in text
    if profile == "coarse":
        assert "Diagnostic edge: FAIL" in text and "Required acceptance edge: FAIL" not in text
    if profile == "zero":
        assert "error 0 m" in text and "error 0 Pa" in text


@pytest.mark.parametrize("target", ["inside", "existing", "extension", "directory"])
def test_unsafe_outputs(plan, tmp_path, monkeypatch, target):
    fake_native(monkeypatch)
    root = study.run_forced_joint_study(plan, tmp_path / "runs")
    existing = tmp_path / "existing.md"
    existing.write_text("keep")
    path = {"inside": root / "report.md", "existing": existing,
            "extension": tmp_path / "report.txt", "directory": tmp_path}[target]
    with pytest.raises(ValueError):
        export_forced_joint_report(root, path)
    assert existing.read_text() == "keep"
    assert not (root / "report.md").exists()
    assert not (tmp_path / "report.txt").exists()


@pytest.mark.parametrize("mutation", ["snapshot", "inventory", "results", "solver", "incomplete"])
def test_replay_before_output(plan, tmp_path, monkeypatch, mutation):
    fake_native(monkeypatch)
    root = study.run_forced_joint_study(plan, tmp_path / "runs")
    expected = deepcopy(study.read_forced_joint_study(root)["report"])
    if mutation == "snapshot":
        expected["status"] = "changed"
    elif mutation == "inventory":
        (root / "extra.txt").write_text("unaccounted")
    elif mutation == "solver":
        path = root / expected["records"][0] / "synthetic.json"
        child = json.loads(path.read_text())
        child["report"]["executable_sha256"] = "b" * 64
        path.write_text(json.dumps(child))
        reseal(root)
        expected = None
    else:
        report = deepcopy(expected)
        if mutation == "results":
            report["results"]["rows"][0]["samples"] += 1
        else:
            report["status"] = "cancelled"
        (root / "run.json").write_text(json.dumps(report))
        reseal(root)
        expected = None
    output = tmp_path / "new-parent" / "report.md"
    with pytest.raises(ValueError):
        export_forced_joint_report(root, output, expected_report=expected)
    assert not output.parent.exists()


def test_exclusive_creation_race(plan, tmp_path, monkeypatch):
    fake_native(monkeypatch)
    root = study.run_forced_joint_study(plan, tmp_path / "runs")
    output = tmp_path / "report.md"
    original = Path.open
    def race(path, mode="r", *args, **kwargs):
        if path == output and mode == "x":
            with original(path, "w") as stream:
                stream.write("concurrent writer")
        return original(path, mode, *args, **kwargs)
    monkeypatch.setattr(Path, "open", race)
    with pytest.raises(FileExistsError):
        export_forced_joint_report(root, output)
    assert output.read_text() == "concurrent writer"


def test_cli_exports_failed_criteria_and_rejects_invalid(plan, tmp_path, monkeypatch, capsys):
    from anvil.cli import main
    fake_native(monkeypatch, profile=lambda t, r: r.modes * 1e-5)
    root = study.run_forced_joint_study(plan, tmp_path / "runs")
    output = tmp_path / "report.md"
    assert main(["export-forced-joint-report", str(root), "--output", str(output)]) == 0
    assert "Final 2x2 corner: FAIL" in output.read_text()
    assert main(["export-forced-joint-report", str(root), "--output", str(output)]) == 2
    assert "new Markdown" in capsys.readouterr().err
