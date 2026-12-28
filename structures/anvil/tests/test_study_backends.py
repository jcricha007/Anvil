"""Study routing/provenance/partial archives; native processes are synthetic."""
import json
from pathlib import Path
import sys
from threading import Event

import numpy as np
import pytest
from pydantic import ValidationError

from anvil.archives import read_run
from anvil.backends.mystran import MystranBackend
from anvil.cases import PlateDefinition
from anvil.cli import main
from anvil.io import export_study, export_project_study, read_case
from anvil.models import CaseError, SolveError
from anvil.project_studies import ProjectStudyRequest, ProjectStudyResult, run_project_study
from anvil.regions import read_mesh_project
from anvil.studies import StudyRequest, StudyResult, run_mesh_study
from anvil import mystran_native as native
from test_mystran_backend import tension_fixture, forbid_solidspy
from test_mystran_elements import element_text
from test_mystran_native import arrays, f06_text

EXAMPLES = Path(__file__).resolve().parents[1]/'examples'


def request_and_runner(project_mode, **settings):
    if project_mode:
        return ProjectStudyRequest(project=read_mesh_project(EXAMPLES/'tension-mesh-project.json'),
            max_levels=3, **settings), run_project_study, export_project_study
    return StudyRequest(plate=PlateDefinition(nx=2, ny=1, mode='tension', force_n=1000),
                        max_levels=3, **settings), run_mesh_study, export_study


def fake_study_execution(monkeypatch, *, fail_level=None):
    calls = []
    def execute(argv, cwd, timeout_s, label, *, on_start=None):
        (cwd/f'{label}.stdout.log').write_text('MYSTRAN Version 19.0.0\n', encoding='ascii')
        (cwd/f'{label}.stderr.log').write_text('', encoding='ascii')
        if label != 'solve':
            return
        on_start()
        case = read_case(next((cwd.parent/'inputs').glob('*/case.json')))
        calls.append(case)
        if len(calls) == fail_level:
            raise SolveError('Synthetic native solve failure')
        exact = tension_fixture(case)
        u, r = arrays(exact)
        r[:] = 0
        xy = np.asarray(case.nodes)
        for load in case.loads:
            node = next(i for i, p in enumerate(xy) if p[0] == 0 and p[1] == xy[load.node, 1])
            r[node, 0] -= load.fx_n
        (cwd/'model.F06').write_text(f06_text(u, r).replace('* * * END OF JOB * * *', '') +
                                    element_text(case, exact), encoding='ascii')
    monkeypatch.setattr(native, '_execute', execute)
    forbid_solidspy(monkeypatch)
    return calls


@pytest.mark.parametrize('project_mode', [False, True])
def test_native_study_routes_every_level_and_archives_provenance(monkeypatch, tmp_path, project_mode):
    request, runner, exporter = request_and_runner(project_mode, backend='mystran')
    calls = fake_study_execution(monkeypatch)
    run = runner(request, backend=MystranBackend(sys.executable, diagnostics_root=tmp_path/'native'))
    assert len(calls) == len(run.results) == 3
    assert run.report.stop_reason == 'tolerance_met'
    assert run.report.request.backend == 'mystran'
    assert {r.backend for r in run.report.levels} == {'mystran'}
    assert {r.backend_version for r in run.report.levels} == {'19.0.0'}
    folder = exporter(run, tmp_path/'archive')
    manifest = json.loads((folder/'manifest.json').read_text(encoding='utf-8'))
    assert manifest['backend'] == 'mystran' and manifest['backend_version'] == '19.0.0'
    for entry in json.loads((folder/'levels.json').read_text(encoding='utf-8')):
        loaded = read_run(folder/entry['directory'])
        assert loaded.result.backend == entry['backend'] == 'mystran'
        assert (loaded.mesh_project is not None) == project_mode
    assert len(list((tmp_path/'native').glob('mystran-solve-*/native-check.json'))) == 3


@pytest.mark.parametrize('project_mode', [False, True])
@pytest.mark.parametrize('fail_level', [1, 2, 3])
def test_failure_archives_only_completed_levels_and_lineage(monkeypatch, tmp_path, project_mode, fail_level):
    request, runner, exporter = request_and_runner(project_mode, backend='mystran')
    fake_study_execution(monkeypatch, fail_level=fail_level)
    run = runner(request, backend=MystranBackend(sys.executable, diagnostics_root=tmp_path/'native'))
    assert run.report.stop_reason == 'solver_failed' and run.report.failed_level == fail_level
    assert len(run.results) == len(run.report.levels) == fail_level-1
    assert 'Diagnostics:' in run.report.failure
    if project_mode:
        assert len(run.refinements) == max(fail_level-2, 0)
    folder = exporter(run, tmp_path/'archive')
    entries = json.loads((folder/'levels.json').read_text(encoding='utf-8'))
    assert len(entries) == fail_level-1
    for entry in entries:
        assert read_run(folder/entry['directory']).result.backend == 'mystran'


@pytest.mark.parametrize('project_mode', [False, True])
def test_native_study_cancellation_preserves_completed_level(monkeypatch, tmp_path, project_mode):
    request, runner, exporter = request_and_runner(project_mode, backend='mystran')
    calls = fake_study_execution(monkeypatch)
    event = Event()
    run = runner(request, backend=MystranBackend(sys.executable, diagnostics_root=tmp_path/'native'),
                 progress=lambda row: event.set(), cancelled=event.is_set)
    assert len(calls) == 1 and run.report.stop_reason == 'cancelled'
    assert len(run.results) == 1 and run.report.failure is None
    exporter(run, tmp_path/'archive')


@pytest.mark.parametrize('project_mode', [False, True])
@pytest.mark.parametrize('fault', ['backend', 'version'])
def test_backend_or_version_changes_never_mix_results(tmp_path, project_mode, fault):
    pytest.importorskip('solidspy')
    from anvil.service import solve_case
    request, runner, exporter = request_and_runner(project_mode)
    class ChangingBackend:
        calls = 0
        def solve(self, case):
            self.calls += 1
            result = solve_case(case)
            if self.calls == 2:
                if fault == 'backend': result.backend = 'different'
                else: result.backend_version = 'different'
            return result
    run = runner(request, backend=ChangingBackend())
    assert run.report.stop_reason == 'solver_failed' and run.report.failed_level == 2
    assert len(run.results) == 1
    assert 'mixed-' in run.report.failure
    exporter(run, tmp_path)


@pytest.mark.parametrize('project_mode', [False, True])
def test_cli_override_and_partial_failure_return_code(monkeypatch, tmp_path, capsys, project_mode):
    request, _, _ = request_and_runner(project_mode)
    path = tmp_path/'study.json'
    path.write_text(request.model_dump_json(), encoding='utf-8')
    fake_study_execution(monkeypatch, fail_level=2)
    code = main(['converge-project' if project_mode else 'converge', str(path), '--backend', 'mystran',
                 '--executable', sys.executable, '--output', str(tmp_path/'runs')])
    assert code == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload['backend'] == 'mystran' and payload['stop_reason'] == 'solver_failed'
    assert payload['completed_levels'] == 1 and payload['failed_level'] == 2
    folder = Path(payload['study_directory'])
    assert folder.is_dir() and (folder/'manifest.json').is_file()
    assert request.backend == 'solidspy'  # CLI override does not edit source document.


@pytest.mark.parametrize('project_mode', [False, True])
def test_legacy_requests_normalize_and_archive_tampering_is_rejected(tmp_path, project_mode):
    pytest.importorskip('solidspy')
    request, runner, exporter = request_and_runner(project_mode)
    legacy = request.model_dump()
    legacy.pop('backend')
    legacy['schema_version'] = '1.0'
    upgraded = type(request).model_validate(legacy)
    assert upgraded.schema_version == '1.1' and upgraded.backend == 'solidspy'
    with pytest.raises(ValidationError, match='Legacy study'):
        type(request).model_validate(dict(legacy, backend='mystran'))
    run = runner(upgraded)
    run.results[-1].backend = 'mystran'
    with pytest.raises((CaseError, ValidationError)):
        exporter(run, tmp_path/'tampered')
    assert not (tmp_path/'tampered').exists()


@pytest.mark.parametrize('project_mode', [False, True])
def test_cli_uses_saved_backend_when_no_override_is_given(monkeypatch, tmp_path, capsys, project_mode):
    request, _, _ = request_and_runner(project_mode, backend='mystran')
    fake_study_execution(monkeypatch)
    path = tmp_path/'native-study.json'
    path.write_text(request.model_dump_json(), encoding='utf-8')
    assert main(['converge-project' if project_mode else 'converge', str(path), '--executable', sys.executable,
                 '--output', str(tmp_path/'runs')]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload['backend'] == 'mystran' and payload['completed_levels'] == 3
