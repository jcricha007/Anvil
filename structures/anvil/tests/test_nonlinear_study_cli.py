"""Command-line contracts: distinguish completion, tolerance and native availability."""

import json
from pathlib import Path
import pytest
from anvil.cli import main


def test_study_schema_and_unsupported_request(tmp_path, capsys):
    assert main(["schema", "nonlinear-study"]) == 0
    schema = json.loads(capsys.readouterr().out)
    assert schema["properties"]["kind"]["const"] == "nonlinear_study"
    source = tmp_path / "wrong.json"
    source.write_text('{"geometry": {"shape": "step"}}')
    assert main(["run-nonlinear-study", str(source), "--output", str(tmp_path / "runs")]) == 2
    assert "box or cylinder" in capsys.readouterr().err
    assert not (tmp_path / "runs").exists()


@pytest.mark.parametrize("met, expected_exit", [(True, 0), (False, 2)])
def test_completed_study_exit_status_preserves_tolerance_result(tmp_path, capsys, monkeypatch, met, expected_exit):
    import anvil.nonlinear_studies as module

    source = Path(__file__).parents[1] / "examples/nonlinear-study-elastic.json"
    report = dict(completed=True, passed=met, status="criteria_met" if met else "criteria_not_met")
    monkeypatch.setattr(module, "run_nonlinear_study", lambda *args, **kwargs: (tmp_path, report))
    assert main(["run-nonlinear-study", str(source), "--output", str(tmp_path)]) == expected_exit
    result = json.loads(capsys.readouterr().out)
    assert result["completed"] and result["passed"] is met
    assert result["status"] == report["status"]


@pytest.mark.parametrize("required, expected_exit", [(False, 0), (True, 1)])
def test_native_study_gate_missing_binary_is_explicit(tmp_path, capsys, required, expected_exit):
    arguments = ["acceptance-nonlinear-studies", "--output", str(tmp_path),
                 "--executable", str(tmp_path / "missing-calculix")]
    if required:
        arguments.append("--require-native")
    assert main(arguments) == expected_exit
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "native_unavailable" and not result["passed"]
    assert (Path(result["directory"]) / "run.json").is_file()


def test_inspection_refuses_incomplete_archive(tmp_path, capsys):
    (tmp_path / "run.json").write_text('{"kind":"nonlinear_study_run", "completed": false}')
    assert main(["inspect-nonlinear-study", str(tmp_path)]) == 2
    assert "Only complete" in capsys.readouterr().err
