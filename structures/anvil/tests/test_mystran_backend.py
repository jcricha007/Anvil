"""Analytical source-format fixtures test routing and fail-closed native solves.

The native process is mocked here. Real executable acceptance is separate.
"""
import builtins
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import numpy as np
import pytest

from anvil.archives import read_run
from anvil.backends.mystran import MystranBackend
from anvil.cases import rectangular_case
from anvil.cli import main
from anvil import mystran_native as native
from anvil.models import CaseError
from anvil.service import solve_case
from test_mystran_elements import element_text
from test_mystran_native import arrays, f06_text


def tension_fixture(case):
    """Closed-form axial tension and Poisson contraction, with no FE solve."""
    force = sum(load.fx_n for load in case.loads)
    xy = np.asarray(case.nodes)
    sigma = force/(np.ptp(xy[:, 1])*case.thickness_m)
    eps = sigma/case.material.young_modulus_pa
    u = np.column_stack([eps*xy[:, 0], -case.material.poisson_ratio*eps*xy[:, 1]])
    r = np.zeros_like(u)
    r[xy[:, 0] == 0, 0] = -force/2
    return SimpleNamespace(displacement_m=u.tolist(), reaction_n=r.tolist(),
        element_stress_pa=np.tile([sigma, 0, 0], (len(case.triangles), 1)).tolist(),
        element_strain=np.tile([eps, -case.material.poisson_ratio*eps, 0], (len(case.triangles), 1)).tolist())


def forbid_solidspy(monkeypatch):
    original = builtins.__import__
    def guarded(name, *args, **kwargs):
        if name.split('.')[0] == 'solidspy':
            raise AssertionError('Native solving must not import SolidsPy')
        return original(name, *args, **kwargs)
    monkeypatch.setattr(builtins, '__import__', guarded)
    def forbidden(*args, **kwargs):
        raise AssertionError('Native solving must not run a reference solver')
    monkeypatch.setattr(native, 'solve_case', forbidden)


def synthetic_native(monkeypatch, case, modify=None, nodal_modify=None):
    exact = tension_fixture(case)
    u, r = arrays(exact)
    if nodal_modify:
        nodal_modify(u, r)
    calls = []
    def execute(argv, cwd, timeout_s, label, *, on_start=None):
        calls.append(label)
        (cwd/f'{label}.stdout.log').write_text('MYSTRAN Version 19.0.0\n', encoding='ascii')
        (cwd/f'{label}.stderr.log').write_text('', encoding='ascii')
        if label == 'solve':
            on_start()
            text = f06_text(u, r).replace('* * * END OF JOB * * *', '') + element_text(case, exact, modify=modify)
            (cwd/'model.F06').write_text(text, encoding='ascii')
    monkeypatch.setattr(native, '_execute', execute)
    forbid_solidspy(monkeypatch)
    return exact, calls


def test_native_backend_never_calls_reference_and_keeps_audit(monkeypatch, tmp_path):
    case = rectangular_case(nx=1, ny=1, mode='tension', force_n=1000)
    exact, calls = synthetic_native(monkeypatch, case)
    result = solve_case(case, backend=MystranBackend(sys.executable, diagnostics_root=tmp_path))
    assert result.backend == 'mystran' and calls == ['version', 'solve']
    np.testing.assert_allclose(result.element_stress_pa, exact.element_stress_pa, atol=5, rtol=1e-5)
    folder = next(tmp_path.glob('mystran-solve-*'))
    report = json.loads((folder/'native-check.json').read_text(encoding='utf-8'))
    assert report['kind'] == 'mystran_solve' and report['status'] == 'solve_passed' and report['passed']
    assert not (folder/'reference-result.json').exists()
    assert not any('reference' in key for key in report['element_checks'])
    assert 'displacement_relative' not in report['checks']
    assert 'native-result.json' in report['files']
    assert str(folder) in '\n'.join(result.warnings)


@pytest.mark.parametrize('fault', ['stress', 'strain', 'face', 'vm', 'fiber', 'transverse', 'reaction', 'fixed', 'rotation'])
def test_bad_native_physics_cannot_return_a_result(monkeypatch, tmp_path, fault):
    case = rectangular_case(nx=1, ny=1, mode='tension', force_n=1000)
    def modify(name, j, pair):
        if j != 0:
            return
        if name == 'STRESSES':
            if fault == 'stress':
                for row in pair: row[1] *= 2
            if fault == 'face': pair[1][1] *= 2
            if fault == 'vm': pair[0][7] *= 2
            if fault == 'fiber': pair[0][0] = 0
            if fault == 'transverse': pair[0][8] = 1e6
        if name == 'STRAINS' and fault == 'strain':
            for row in pair: row[1] *= 2
    def nodal_modify(u, r):
        if fault == 'reaction': r[0, 0] *= 2
        if fault == 'fixed': u[0, 0] = .001
        if fault == 'rotation': u[0, 5] = 1
    synthetic_native(monkeypatch, case, modify, nodal_modify)
    with pytest.raises(native.NativeCheckError) as failure:
        solve_case(case, backend=MystranBackend(sys.executable, diagnostics_root=tmp_path))
    report = json.loads((failure.value.directory/'native-check.json').read_text(encoding='utf-8'))
    assert not report['passed']
    assert not (failure.value.directory/'native-result.json').exists()


@pytest.mark.parametrize('project_mode', [False, True])
def test_cli_native_case_and_project_archive_reopen_without_reference(monkeypatch, tmp_path, capsys, project_mode):
    from anvil.regions import read_mesh_project, build_region_case
    from anvil.cases import rectangular_case
    if project_mode:
        project = read_mesh_project(Path(__file__).resolve().parents[1]/'examples/tension-mesh-project.json')
        case = build_region_case(project)
    else:
        case = rectangular_case(nx=1, ny=1, mode='tension', force_n=1000)
    # The supplied tension project has a two-segment edge: distribute exact axial
    # reactions using its edge quadrature rather than assume equal nodal shares.
    exact = tension_fixture(case)
    r = np.zeros_like(exact.reaction_n)
    xy = np.asarray(case.nodes)
    for load in case.loads:
        left = next(i for i, p in enumerate(xy) if p[0] == 0 and p[1] == xy[load.node, 1])
        r[left, 0] -= load.fx_n
    def nodal_modify(u, reactions):
        reactions[:, :2] = r
    synthetic_native(monkeypatch, case, nodal_modify=nodal_modify)
    source = tmp_path/'input.json'
    source.write_text((project if project_mode else case).model_dump_json(), encoding='utf-8')
    assert main(['solve-project' if project_mode else 'solve', str(source), '--backend', 'mystran',
                 '--executable', sys.executable, '--output', str(tmp_path/'runs')]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload['backend'] == 'mystran'
    loaded = read_run(payload['run_directory'])
    assert loaded.result.backend == 'mystran'
    assert (loaded.mesh_project is not None) == project_mode


def test_named_backend_uses_explicit_environment_and_does_not_fall_back(monkeypatch, tmp_path):
    monkeypatch.delenv('ANVIL_MYSTRAN_EXECUTABLE', raising=False)
    forbid_solidspy(monkeypatch)
    with pytest.raises(CaseError, match='ANVIL_MYSTRAN_EXECUTABLE'):
        solve_case(rectangular_case(nx=1, ny=1), backend='mystran')


def test_cli_rejects_native_options_for_default_solver(tmp_path, capsys):
    case = tmp_path/'case.json'
    case.write_text(rectangular_case(nx=1, ny=1).model_dump_json(), encoding='utf-8')
    assert main(['solve', str(case), '--executable', sys.executable, '--output', str(tmp_path/'runs')]) == 2
    assert 'only --backend mystran' in capsys.readouterr().err
    assert not (tmp_path/'runs').exists()
