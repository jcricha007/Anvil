from pathlib import Path
import json
import shutil

import numpy as np
import pytest

from anvil.harmonic import physical_field, reconstruct_harmonic
from anvil.harmonic_studies import (
    FIELDS, HarmonicSensitivityRequest, vector_cycle_peak, frequency_grid,
    study_harmonic_sensitivity, export_harmonic_sensitivity, main, _compare,
)
from test_harmonic import native_request, FIXTURE


def plan():
    return HarmonicSensitivityRequest(harmonic=native_request(), mode_counts=[1, 2, 3])


def test_vector_peak_is_not_norm_of_component_amplitudes():
    result = vector_cycle_peak([1., 1j, 0.])
    assert result['amplitude'] == pytest.approx(1.)
    assert np.linalg.norm(abs(np.array([1., 1j, 0.]))) == pytest.approx(np.sqrt(2))
    assert vector_cycle_peak([3+4j, 0, 0])['amplitude'] == pytest.approx(5)
    assert vector_cycle_peak([0, 0, 0])['phase_rad'] == 0


def test_exact_peak_matches_independent_svd_and_recovered_phase():
    rng = np.random.default_rng(41)
    z = rng.normal(size=(7, 11, 3)) + 1j*rng.normal(size=(7, 11, 3))
    result = vector_cycle_peak(z)
    oracle = np.linalg.svd(np.stack([z.real, -z.imag], axis=-1), compute_uv=False)[..., 0]
    np.testing.assert_allclose(result['amplitude'], oracle, rtol=1e-14)
    for index in np.ndindex(z.shape[:-1]):
        assert np.linalg.norm(physical_field(z[index], result['phase_rad'][index])) == pytest.approx(oracle[index], rel=1e-14)
    phase_shift = vector_cycle_peak(z*np.exp(.83j))
    np.testing.assert_allclose(phase_shift['amplitude'], result['amplitude'], rtol=1e-14)
    rotation, _ = np.linalg.qr(rng.normal(size=(3, 3)))
    np.testing.assert_allclose(vector_cycle_peak(z @ rotation)['amplitude'], result['amplitude'], rtol=1e-14)


@pytest.mark.parametrize('scale', [1e-300, 1e300])
def test_scaled_peak_stays_representable(scale):
    assert vector_cycle_peak([scale, scale*1j, 0])['amplitude'] == pytest.approx(scale, rel=1e-14, abs=0)


@pytest.mark.parametrize('bad', [1, [], [1, 2], [1, np.nan, 0], [np.inf, 0, 0], [1.7e308, 1.7e308, 0]])
def test_bad_peak_rejected(bad):
    with pytest.raises(ValueError):
        vector_cycle_peak(bad)


def test_frequency_grids_nested_and_endpoints_exact():
    coarse = [10., 33., 100.]
    fine = frequency_grid(coarse, 4)
    assert len(fine) == 9
    np.testing.assert_array_equal(fine[::4], coarse)
    np.testing.assert_array_equal(fine[::2], frequency_grid(coarse, 2))
    with pytest.raises(ValueError, match='distinctly'):
        frequency_grid([1., np.nextafter(1., 2.)], 4)


@pytest.mark.parametrize('update', [
    {'mode_counts': [1, 1, 3]}, {'mode_counts': [1, 2, 4]},
    {'mode_counts': [0, 2, 3]}, {'mode_counts': [True, 2, 3]},
    {'relative_tolerance': 0}, {'relative_tolerance': float('nan')},
    {'displacement_absolute_m': -1},
])
def test_plan_contract_rejections(update):
    with pytest.raises(ValueError):
        HarmonicSensitivityRequest.model_validate(plan().model_dump() | update)


def test_plan_frequency_budget_and_mutation_revalidation(monkeypatch):
    p = plan()
    for hz in ([1.], list(range(1, 78))):
        p.harmonic.frequencies_hz = hz
        with pytest.raises(ValueError):
            HarmonicSensitivityRequest.model_validate(p.model_dump())
    p = plan()
    import anvil.harmonic_studies as module
    monkeypatch.setattr(module, 'MAX_COMPONENT_SAMPLES', 1)
    with pytest.raises(ValueError, match='budget'):
        study_harmonic_sensitivity(p, FIXTURE)


def test_checked_native_study_fields_edges_and_full_basis_agreement():
    p = plan()
    report = study_harmonic_sensitivity(p, FIXTURE)
    assert len(report['rows']) == 5
    assert len(report['edges']) == 4
    assert sum(e['acceptance'] for e in report['edges']) == 2
    assert not report['native_harmonic_executed']
    assert report['criteria_met'] == all(e['passed'] for e in report['edges'] if e['acceptance'])
    assert 'continuous-frequency' in report['limitations']
    fine = frequency_grid(p.harmonic.frequencies_hz, 4).tolist()
    response = reconstruct_harmonic(p.harmonic.model_copy(update={'frequencies_hz': fine}), FIXTURE)
    row = next(r for r in report['rows'] if r['refinement'] == 4 and r['mode_count'] == 3)
    for key in FIELDS:
        assert row['peaks'][key]['amplitude'] == pytest.approx(np.max(vector_cycle_peak(response[key])['amplitude']), rel=1e-13)
    json.dumps(report, allow_nan=False)


def test_zero_load_evidence():
    p = plan()
    p.harmonic.load_factor = 0
    result = study_harmonic_sensitivity(p, FIXTURE)
    assert result['criteria_met']
    assert all(row['peaks'][key]['amplitude'] == 0 for row in result['rows'] for key in FIELDS)


def test_phase_error_not_hidden_by_equal_amplitudes():
    left = {key: np.array([[[1., 0., 0.]]], dtype=complex) for key in FIELDS}
    right = {key: -value for key, value in left.items()}
    edge = _compare(left, right, dict.fromkeys(FIELDS, 0), .01, True)
    assert not edge['passed']
    for check in edge['checks'].values():
        assert check['sampled_node_cycle_peaks']['passed']
        assert not check['complex_components']['passed']
        assert check['complex_components']['error'] == 2


def test_node_peak_change_not_hidden_by_same_global_maximum():
    left = {key: np.array([[[1., 0, 0], [0, 0, 0]]], dtype=complex) for key in FIELDS}
    right = {key: value[:, ::-1] for key, value in left.items()}
    result = _compare(left, right, dict.fromkeys(FIELDS, 0), .01, False)
    assert not result['passed']
    assert all(c['sampled_node_cycle_peaks']['error'] == 1 for c in result['checks'].values())


def test_refined_grid_detects_missed_resonance():
    from anvil.harmonic import modal_harmonic_response
    def evaluate(hz):
        response = modal_harmonic_response([2*np.pi], [[1]], [[1]], [[(2*np.pi)**2]], [1], hz, .001)
        return {key: np.pad(response[key][..., None], ((0, 0), (0, 0), (0, 2))) for key in FIELDS}
    a, b = evaluate([.5, 1.5]), evaluate([.5, 1, 1.5])
    result = _compare(a, b, dict.fromkeys(FIELDS, 0), .02, False)
    assert not result['passed']


def test_repeated_mode_cutoff_rejected(monkeypatch):
    import anvil.eigen_archives as module
    original = module.read_eigen_run
    def clustered(directory):
        loaded = original(directory)
        loaded['result']['modes'][1]['eigenvalue'] = loaded['result']['modes'][0]['eigenvalue']
        return loaded
    monkeypatch.setattr(module, 'read_eigen_run', clustered)
    with pytest.raises(ValueError, match='cluster'):
        study_harmonic_sensitivity(plan(), FIXTURE)


def test_request_identity_and_corruption_rejected(tmp_path):
    p = plan()
    p.harmonic.density_kg_m3 *= 2
    with pytest.raises(ValueError, match='match'):
        study_harmonic_sensitivity(p, FIXTURE)
    source = tmp_path / 'source'
    shutil.copytree(FIXTURE, source)
    with (source / 'native/model.dat').open('ab') as stream:
        stream.write(b'changed')
    with pytest.raises(ValueError):
        export_harmonic_sensitivity(plan(), source, tmp_path/'missing.json')
    assert not (tmp_path/'missing.json').exists()


def test_export_non_overwrite_containment_and_failed_criteria(tmp_path):
    p = plan()
    p.relative_tolerance = 1e-12
    p.displacement_absolute_m = p.velocity_absolute_m_s = p.acceleration_absolute_m_s2 = 0
    target = tmp_path/'evidence.json'
    result = export_harmonic_sensitivity(p, FIXTURE, target)
    assert not result['criteria_met']
    assert json.loads(target.read_text()) == result
    with pytest.raises(ValueError, match='new JSON'):
        export_harmonic_sensitivity(p, FIXTURE, target)
    with pytest.raises(ValueError, match='outside'):
        export_harmonic_sensitivity(p, FIXTURE, FIXTURE/'invalid.json')


def test_cli_success_and_failure(tmp_path, capsys):
    request = tmp_path/'request.json'
    request.write_text(plan().model_dump_json())
    target = tmp_path/'evidence.json'
    assert main([str(request), str(FIXTURE), '--output', str(target)]) == 0
    assert 'local_sensitivity' in capsys.readouterr().out
    with pytest.raises(SystemExit) as exc:
        main([str(request), str(FIXTURE), '--output', str(target)])
    assert exc.value.code == 2


def test_source_manifest_digest_bound_to_evidence():
    import hashlib
    result = study_harmonic_sensitivity(plan(), FIXTURE)
    assert result['eigen_manifest_sha256'] == hashlib.sha256((FIXTURE/'run.json').read_bytes()).hexdigest()


def test_manifest_change_during_replay_refused(monkeypatch):
    import anvil.harmonic_studies as module
    original = module._bytes
    calls = 0
    def changed(path, *args):
        nonlocal calls
        data = original(path, *args)
        if Path(path).name == 'run.json':
            calls += 1
            if calls == 2:
                return data + b'\n'
        return data
    monkeypatch.setattr(module, '_bytes', changed)
    with pytest.raises(ValueError, match='manifest changed'):
        study_harmonic_sensitivity(plan(), FIXTURE)


def test_cli_duplicate_keys_rejected(tmp_path):
    request = tmp_path/'duplicate.json'
    request.write_text('{"mode_counts": [1,2,3], "mode_counts": [1,2,3]}')
    with pytest.raises(SystemExit) as exc:
        main([str(request), str(FIXTURE), '--output', str(tmp_path/'never.json')])
    assert exc.value.code == 2
    assert not (tmp_path/'never.json').exists()
