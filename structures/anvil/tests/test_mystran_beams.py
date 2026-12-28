"""Source-format fixtures exercise the bridge; these do not execute MYSTRAN."""
import json
from pathlib import Path
import sys

import numpy as np
import pytest

from anvil import mystran_native as native
from anvil.beams import BeamCantilever, beam_reference
from anvil.cli import main
from anvil.models import CaseError, SolveError
from anvil.mystran_beams import check_mystran_beam, compare_beam_nodal
from test_mystran_native import f06_text


def fake_beam_execution(monkeypatch, b, *, mode='ok'):
    calls = []
    ref = beam_reference(b)
    u, r = np.array(ref['displacement_6dof']), np.array(ref['spc_force_6dof'])
    if mode == 'wrong_values':
        u[-1, 1] *= 1.1
    def execute(argv, cwd, timeout_s, label, *, on_start=None):
        calls.append(label)
        version = '18.0.0' if mode == 'wrong_version' else '19.0.0'
        (cwd/f'{label}.stdout.log').write_text(f'MYSTRAN Version {version}\n', encoding='ascii')
        (cwd/f'{label}.stderr.log').write_text('', encoding='ascii')
        if label == 'solve':
            on_start()
            if mode == 'timeout':
                raise SolveError('MYSTRAN solve timed out')
            text = f06_text(u, r)
            if mode == 'incomplete':
                text = text.replace('* * * END OF JOB * * *', '')
            if mode == 'fatal':
                text += '*ERROR 123: failed\n'
            (cwd/'model.F06').write_text(text, encoding='ascii')
    monkeypatch.setattr(native, '_execute', execute)
    return calls


def test_native_bridge_success_is_versioned_and_hashed(tmp_path, monkeypatch):
    b = BeamCantilever(angle_deg=37, shear_factor=5/6, axial_force_n=700, end_moment_nm=12)
    calls = fake_beam_execution(monkeypatch, b)
    checked = check_mystran_beam(b, tmp_path, executable=sys.executable)
    assert calls == ['version', 'solve']
    report = checked.report
    assert report['passed'] and report['native_solver_executed'] and report['native_solver_completed']
    assert report['native_version'] == '19.0.0'
    assert report['status'] == 'beam_check_passed'
    saved = json.loads((checked.directory/'beam-check.json').read_text(encoding='utf-8'))
    assert saved == report
    for name, digest in report['files'].items():
        assert native._hash(checked.directory/name) == digest
    assert checked.result is None  # Separate contract, never a membrane AnalysisResult.


@pytest.mark.parametrize('mode', ['wrong_version', 'timeout', 'incomplete', 'fatal'])
def test_native_bridge_fails_and_retains_diagnostics(tmp_path, monkeypatch, mode):
    b = BeamCantilever(); calls = fake_beam_execution(monkeypatch, b, mode=mode)
    with pytest.raises(native.NativeCheckError) as error:
        check_mystran_beam(b, tmp_path, executable=sys.executable)
    report = json.loads((error.value.directory/'beam-check.json').read_text(encoding='utf-8'))
    assert not report['passed'] and report['status'] == 'failed'
    assert report['error']
    assert report['files']
    if mode == 'wrong_version':
        assert calls == ['version'] and not report['native_solver_executed']


def test_bad_comparison_returns_failure_and_cli_nonzero(tmp_path, monkeypatch, capsys):
    b = BeamCantilever(); fake_beam_execution(monkeypatch, b, mode='wrong_values')
    path = tmp_path/'beam.json'; path.write_text(b.model_dump_json(), encoding='utf-8')
    assert main(['check-mystran-beam', str(path), '--executable', sys.executable, '--output', str(tmp_path)]) == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload['status'] == 'comparison_failed' and not payload['passed']
    assert Path(payload['check_directory'], 'native-nodal.json').exists()


@pytest.mark.parametrize('timeout', [0, -1, float('nan'), float('inf'), 3601])
def test_timeout_preflight_no_export(tmp_path, timeout):
    with pytest.raises(CaseError):
        check_mystran_beam(BeamCantilever(), tmp_path, timeout_s=timeout)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize('corrupt', ['nan', 'missing', 'wrong_dofs'])
def test_incomplete_or_nonfinite_results_fail(corrupt):
    b = BeamCantilever(); ref = beam_reference(b)
    if corrupt == 'nan':
        ref['displacement_6dof'][2][0] = float('nan')
    elif corrupt == 'missing':
        ref['spc_force_6dof'].pop()
    else:
        ref['displacement_6dof'] = [[0]*3]*(b.elements+1)
    with pytest.raises(SolveError):
        compare_beam_nodal(b, ref)
