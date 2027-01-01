"""Isolation reports preserve missing, crashed and skipped outcomes."""
import importlib.util
import json
from pathlib import Path
import subprocess
from types import SimpleNamespace

import pytest

SPEC = importlib.util.spec_from_file_location('isolated_regression', Path(__file__).parents[1]/'scripts/Test-IsolatedRegression.py')
runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner)
GOOD = '<testsuites><testsuite tests="2"><testcase name="pass"/><testcase name="native"><skipped message="Requires solver"/></testcase></testsuite></testsuites>'


@pytest.fixture
def root(tmp_path):
    root = tmp_path/'repo/structures/anvil'
    (root/'src').mkdir(parents=True)
    (root/'tests').mkdir()
    (root/'pyproject.toml').write_text('[project]\nname="fixture"\n')
    for name in ('test_alpha.py', 'test_beta.py'):
        (root/'tests'/name).write_text('def test_valid(): pass\n')
    return root


def fake_run(monkeypatch, root, behavior=None):
    calls = []
    def execute(command, **kwargs):
        calls.append(command)
        assert '_pytest_native_bootstrap.py' in command[2]
        assert 'PYTEST_ADDOPTS' not in kwargs['env']
        assert 'PYTEST_CURRENT_TEST' not in kwargs['env']
        assert 'PYVISTA_OFF_SCREEN' not in kwargs['env']
        assert command[1] == '-u'
        if '--anvil-collect-json' in command:
            target = Path(command[command.index('--anvil-collect-json')+1])
            path = Path(command[3])
            collection_root = root if path.is_relative_to(root) else root.parents[1]
            prefix = path.relative_to(collection_root).as_posix()
            target.write_text(json.dumps([prefix+'::test_one', prefix+'::test_two']))
            return SimpleNamespace(returncode=0)
        base = Path(next(arg.split('=', 1)[1] for arg in command if arg.startswith('--basetemp=')))
        assert base.parent.name == 'tmp' and base.parent.is_dir() and not base.exists()
        xml = Path(next(arg.split('=', 1)[1] for arg in command if arg.startswith('--junitxml=')))
        if behavior: return behavior(command, xml)
        xml.write_text(GOOD)
        return SimpleNamespace(returncode=0)
    monkeypatch.setattr(runner.subprocess, 'run', execute)
    monkeypatch.setenv('PYTEST_ADDOPTS', '-k hidden')
    monkeypatch.setenv('PYTEST_CURRENT_TEST', 'outer test')
    monkeypatch.setenv('PYVISTA_OFF_SCREEN', 'true')
    return calls


def test_every_module_runs_independently_and_skips_remain(monkeypatch, root, tmp_path):
    calls = fake_run(monkeypatch, root)
    output = tmp_path/'evidence'
    report = runner.run(root, output)
    assert len(calls) == 2
    assert calls[0][3] != calls[1][3]
    for command in calls:
        assert ('--capture=sys' in command) == (runner.sys.platform == 'win32')
    assert report['status'] == 'regression_passed'
    assert report['full_inventory_selected']
    assert report['results']['passed'] == report['results']['skipped'] == 2
    assert len(report['results']['skip_reasons']) == 2
    assert not report['native_qualification_claimed']
    assert json.loads((output/'regression-summary.json').read_text()) == report


@pytest.mark.parametrize('fault', ['missing_xml', 'bad_xml', 'crash', 'timeout', 'changed_source', 'zero_tests'])
def test_incomplete_or_failed_module_never_passes(monkeypatch, root, tmp_path, fault):
    def behavior(command, xml):
        if fault == 'timeout': raise subprocess.TimeoutExpired(command, 1)
        if fault != 'missing_xml':
            xml.write_text('bad' if fault == 'bad_xml' else '<testsuites/>' if fault == 'zero_tests' else GOOD)
        if fault == 'changed_source': (root/'src/new.py').write_text('changed')
        return SimpleNamespace(returncode=1 if fault == 'crash' else 0)
    fake_run(monkeypatch, root, behavior)
    report = runner.run(root, tmp_path/'evidence')
    assert report['status'] == 'failed'


def test_focused_selection_is_not_labelled_complete(monkeypatch, root, tmp_path):
    fake_run(monkeypatch, root)
    report = runner.run(root, tmp_path/'evidence', selected=[root/'tests/test_alpha.py'])
    assert report['status'] == 'regression_passed'
    assert report['scope'] == 'focused module regression'
    assert not report['full_inventory_selected']


def test_duplicate_outside_selection_and_existing_output(monkeypatch, root, tmp_path):
    calls = fake_run(monkeypatch, root)
    selected = root/'tests/test_alpha.py'
    for i, selection in enumerate(([selected, selected], [tmp_path/'test_elsewhere.py'])):
        assert runner.run(root, tmp_path/f'evidence-{i}', selected=selection)['status'] == 'failed'
    assert not calls
    with pytest.raises(FileExistsError): runner.run(root, tmp_path/'evidence-0')


def test_sibling_paths_and_inventory(monkeypatch, root, tmp_path):
    repository = root.parents[1]
    for subdir in ('aero/whisper/src', 'software/skyfall/tests', 'software/owned-process/src'):
        (repository/subdir).mkdir(parents=True)
    (repository/'software/skyfall/tests/test_host.py').write_text('def test_valid(): pass\n')
    fake_run(monkeypatch, root)
    report = runner.run(root, tmp_path/'evidence', include_skyfall=True)
    assert report['status'] == 'regression_passed'
    assert len(report['modules']) == 3
    assert len(report['skyfall_source_files']) == 1
    env = runner.environment(root)
    assert str(repository/'aero/whisper/src') in env['PYTHONPATH']
    assert str(repository/'software/skyfall') in env['PYTHONPATH']


@pytest.mark.parametrize('name', ['test_gui_workflow.py', 'test_solids_gui.py'])
def test_legacy_tk_cases_are_collected_and_isolated(monkeypatch, root, tmp_path, name):
    path = root/'tests'/name
    path.write_text('def test_one(): pass\ndef test_two(): pass\n')
    calls = fake_run(monkeypatch, root)
    report = runner.run(root, tmp_path/'evidence', selected=[path])
    assert report['status'] == 'regression_passed'
    assert len(calls) == 3  # One inventory process, two independent case processes.
    row = report['modules'][0]
    assert row['collected_case_ids'] == [p['command'][3] for p in row['processes']]
    assert row['results']['total'] == 4
    assert row['results']['skipped'] == 2


def test_explicit_sibling_isolation_preserves_collected_case_ids(monkeypatch, root, tmp_path):
    path = root.parents[1]/'software/skyfall/tests/test_lifecycle.py'
    path.parent.mkdir(parents=True)
    path.write_text('def test_one(): pass\ndef test_two(): pass\n')
    calls = fake_run(monkeypatch, root)
    report = runner.run(root, tmp_path/'evidence', selected=[path], isolated=[path], include_skyfall=True)
    assert report['status'] == 'regression_passed'
    assert len(calls) == 3
    assert report['selected_modules'] == report['per_case_modules'] == [str(path)]
    row = report['modules'][0]
    assert row['collected_case_ids'] == ['software/skyfall/tests/test_lifecycle.py::test_one',
                                         'software/skyfall/tests/test_lifecycle.py::test_two']
    assert [p['command'][3] for p in row['processes']] == [str(root.parents[1]/node) for node in row['collected_case_ids']]


def test_explicit_isolation_cannot_silently_select_another_module(monkeypatch, root, tmp_path):
    calls = fake_run(monkeypatch, root)
    selected, other = root/'tests/test_alpha.py', root/'tests/test_beta.py'
    report = runner.run(root, tmp_path/'evidence', selected=[selected], isolated=[other])
    assert report['status'] == 'failed'
    assert not calls
