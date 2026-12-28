"""Command routing/exit semantics; native physics has a separate gate."""
import json
import pytest
from anvil.cli import main
from anvil import forced_dynamics_cli as cli
from anvil.forced_time_studies import default_forced_time_study


@pytest.mark.parametrize('passed', [False, True])
def test_time_run_exit(tmp_path, monkeypatch, passed):
    plan = default_forced_time_study()
    request = tmp_path / 'request.json'
    request.write_text(plan.model_dump_json())
    calls = []
    def run(value, root, **kwargs):
        calls.append(value)
        return tmp_path
    monkeypatch.setattr(cli, 'run_forced_time_study', run)
    monkeypatch.setattr(cli, 'read_forced_time_study', lambda path: {'result': {'criteria_met': passed}})
    assert main(['run-forced-time-study', str(request), '--output', str(tmp_path)]) == (0 if passed else 1)
    assert calls == [plan]


def test_time_inspect_export(tmp_path, monkeypatch, capsys):
    plan = default_forced_time_study()
    loaded = {'directory': tmp_path, 'request': plan, 'report': {'status': 'criteria_not_met', 'passed': False, 'request_sha256': 'test'}}
    monkeypatch.setattr(cli, 'read_forced_time_study', lambda path: loaded)
    assert main(['inspect-forced-time-study', str(tmp_path)]) == 0
    assert json.loads(capsys.readouterr().out)['status'] == 'criteria_not_met'
    calls = []
    monkeypatch.setattr(cli, 'export_forced_time_csv', lambda path, output: calls.append((path, output)))
    output = tmp_path / 'study.csv'
    assert main(['export-forced-time-csv', str(tmp_path), '--output', str(output)]) == 0
    assert calls == [(tmp_path, output)]


@pytest.mark.parametrize('required,code', [(False, 0), (True, 1)])
def test_time_acceptance_missing_solver(tmp_path, monkeypatch, required, code):
    from anvil import forced_time_acceptance as acceptance
    monkeypatch.setattr(acceptance, 'forced_time_acceptance', lambda *a, **kw: (tmp_path, {'status': 'native_unavailable', 'passed': False}))
    args = ['acceptance-forced-time', '--output', str(tmp_path)]
    if required:
        args.append('--require-native')
    assert main(args) == code


def test_time_schema(capsys):
    assert main(['schema', 'forced-time-study']) == 0
    assert json.loads(capsys.readouterr().out)['properties']['kind']['const'] == 'forced_time_study'


def test_time_report_export_route(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(cli, "export_forced_time_report", lambda path, output: calls.append((path, output)))
    output = tmp_path / "study.md"
    assert main(["export-forced-time-report", str(tmp_path), "--output", str(output)]) == 0
    assert calls == [(tmp_path, output)]
