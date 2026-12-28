"""CLI semantics and qualification must not conflate execution with criteria."""
import json
from pathlib import Path
from types import SimpleNamespace
import pytest
from anvil import forced_joint_cli as cli
from anvil import forced_joint_acceptance as acceptance
from anvil.forced_joint_studies import default_forced_joint_study


def test_schema_registration(capsys):
    from anvil.cli import main
    assert main(["schema", "forced-joint-study"]) == 0
    schema = json.loads(capsys.readouterr().out)
    assert schema["properties"]["kind"]["const"] == "forced_joint_study"
    assert schema["additionalProperties"] is False


@pytest.mark.parametrize("met,expected", [(True, 0), (False, 1)])
def test_run_exit_code(tmp_path, monkeypatch, met, expected):
    request = tmp_path / "request.json"
    request.write_text(default_forced_joint_study().model_dump_json())
    monkeypatch.setattr(cli, "run_forced_joint_study", lambda *a, **k: tmp_path)
    monkeypatch.setattr(cli, "read_forced_joint_study", lambda *a: dict(result=dict(criteria_met=met)))
    assert cli.dispatch(SimpleNamespace(command="run-forced-joint-study", request=request, output=tmp_path, executable=None)) == expected


def test_inspect_unmet_is_valid_evidence(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "read_forced_joint_study", lambda *a: dict(directory=tmp_path, result=dict(criteria_met=False), report=dict(status="criteria_not_met", request_sha256="abc")))
    assert cli.dispatch(SimpleNamespace(command="inspect-forced-joint-study", directory=tmp_path)) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "criteria_not_met"


def test_acceptance_explicitly_reports_unmet_pulse(tmp_path, monkeypatch):
    monkeypatch.setattr(acceptance, "calculix_executable", lambda *a: Path("ccx"))
    def run(plan, root, **kw):
        root.mkdir(); return root
    monkeypatch.setattr(acceptance, "run_forced_joint_study", run)
    monkeypatch.setattr(acceptance, "export_forced_joint_csv", lambda *a, **kw: None)
    def read(path):
        met = path.name == "zero"
        return dict(report=dict(status="criteria_met" if met else "criteria_not_met"),
                    result=dict(criteria_met=met, rows=[dict(peak_sample_displacement_m=0, peak_sample_ip_von_mises_pa=0)]))
    monkeypatch.setattr(acceptance, "read_forced_joint_study", read)
    folder, report = acceptance.forced_joint_acceptance(tmp_path, require_native=True)
    assert report["passed"] and report["status"] == "execution_checks_passed"
    assert not report["pulse_criteria_met"] and report["pulse_criteria_status"] == "criteria_not_met"
    assert report["benchmarks"][0]["execution_passed"]
    assert "Pulse sensitivity" in report["qualification_scope"]
    assert json.loads((folder / "acceptance.json").read_text())["pulse_criteria_met"] is False


@pytest.mark.parametrize("required,expected", [(False, 0), (True, 1)])
def test_missing_native_exit(required, expected, monkeypatch, tmp_path):
    monkeypatch.setattr(acceptance, "forced_joint_acceptance", lambda *a, **k: (tmp_path, dict(passed=False, status="native_unavailable")))
    assert cli.dispatch(SimpleNamespace(command="acceptance-forced-joint", output=tmp_path, executable=None, require_native=required)) == expected
