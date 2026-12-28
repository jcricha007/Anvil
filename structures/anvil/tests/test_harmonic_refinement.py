import json
import shutil

import numpy as np
import pytest

from anvil.harmonic_refinement import (
    HarmonicRefinementRequest, ResonanceWindow, study_harmonic_refinement,
    export_harmonic_refinement, main,
)
from anvil.harmonic_studies import FIELDS, frequency_grid, _compare
from test_harmonic_studies import plan
from test_harmonic import FIXTURE


def request():
    return HarmonicRefinementRequest(study=plan(), windows=[ResonanceWindow(lower_hz=40, upper_hz=60)])


def test_grid_preserves_band_samples_tolerances_and_exact_nested_subsets():
    p = request()
    refined = p.refined_study()
    assert set(p.study.harmonic.frequencies_hz) < set(refined.harmonic.frequencies_hz)
    assert refined.harmonic.frequencies_hz[0] == 10
    assert refined.harmonic.frequencies_hz[-1] == 100
    a, b = p.study.model_dump(), refined.model_dump()
    a['harmonic'].pop('frequencies_hz'); b['harmonic'].pop('frequencies_hz')
    assert a == b
    np.testing.assert_array_equal(frequency_grid(refined.harmonic.frequencies_hz, 4)[::2],
                                  frequency_grid(refined.harmonic.frequencies_hz, 2))


@pytest.mark.parametrize('window', [
    {'lower_hz': 60, 'upper_hz': 40}, {'lower_hz': 40, 'upper_hz': 40},
    {'lower_hz': -1, 'upper_hz': 10}, {'lower_hz': 1, 'upper_hz': float('inf')},
    {'lower_hz': 1, 'upper_hz': 10, 'intervals': True},
    {'lower_hz': 1, 'upper_hz': 10, 'intervals': 65},
    {'lower_hz': 1, 'upper_hz': np.nextafter(1., 2.)},
])
def test_invalid_windows(window):
    with pytest.raises(ValueError):
        ResonanceWindow(**window)


@pytest.mark.parametrize('windows', [[],
    [{'lower_hz': 0, 'upper_hz': 20}],
    [{'lower_hz': 90, 'upper_hz': 101}],
    [{'lower_hz': 20, 'upper_hz': 40, 'intervals': 64},
     {'lower_hz': 60, 'upper_hz': 80, 'intervals': 64}],
])
def test_invalid_plan_and_budget(windows):
    with pytest.raises(ValueError):
        HarmonicRefinementRequest(study=plan(), windows=windows)


def test_overlaps_deduplicated_and_noop_rejected():
    p = request()
    p.windows.append(p.windows[0])
    assert len(p.refined_study().harmonic.frequencies_hz) == 11
    p.study.harmonic.frequencies_hz = p.refined_study().harmonic.frequencies_hz
    with pytest.raises(ValueError, match='new coarse'):
        p.refined_study()


def test_narrow_resonance_refinement_against_analytic_sdof():
    from anvil.harmonic import modal_harmonic_response
    p = request()
    p.study.harmonic.frequencies_hz = [10., 100.]
    p.windows = [ResonanceWindow(lower_hz=49.8, upper_hz=50.2, intervals=8)]
    def response(grid):
        out = modal_harmonic_response([2*np.pi*50], [[1]], [[1]], [[(2*np.pi*50)**2]], [1], grid, .001)
        return {k: np.pad(out[k][..., None], ((0, 0), (0, 0), (0, 2))) for k in FIELDS}
    coarse = response(frequency_grid(p.study.harmonic.frequencies_hz, 4))
    grid = p.refined_study().harmonic.frequencies_hz
    middle, fine = response(frequency_grid(grid, 2)), response(frequency_grid(grid, 4))
    assert max(abs(fine['displacement_m'].ravel())) > 100*max(abs(coarse['displacement_m'].ravel()))
    assert _compare(middle, fine, dict.fromkeys(FIELDS, 0), .02, False)['passed']
    assert max(abs(fine['displacement_m'].ravel())) == pytest.approx(1/(2*.001*(2*np.pi*50)**2), rel=.002)


def test_checked_evidence_retains_baseline_and_source_identity(tmp_path):
    from anvil.io import case_digest
    p = request()
    target = tmp_path/'evidence.json'
    result = export_harmonic_refinement(p, FIXTURE, target)
    assert result == json.loads(target.read_text())
    assert result['request_sha256'] == case_digest(p)
    assert result['criteria_met'] == result['refined']['criteria_met']
    assert not result['native_harmonic_executed']
    assert result['baseline']['eigen_manifest_sha256'] == result['refined']['eigen_manifest_sha256']
    assert len(result['baseline']['edges']) == len(result['refined']['edges']) == 4
    assert 'continuous-frequency' in result['limitations']
    with pytest.raises(ValueError, match='new JSON'):
        export_harmonic_refinement(p, FIXTURE, target)
    with pytest.raises(ValueError, match='outside'):
        export_harmonic_refinement(p, FIXTURE, FIXTURE/'never.json')


def test_failure_is_evidence_not_exception_and_mutation_revalidated(tmp_path):
    p = request()
    p.study.relative_tolerance = 1e-15
    p.study.displacement_absolute_m = p.study.velocity_absolute_m_s = p.study.acceleration_absolute_m_s2 = 0
    assert not export_harmonic_refinement(p, FIXTURE, tmp_path/'failed.json')['criteria_met']
    p.windows[0].upper_hz = 1000
    with pytest.raises(ValueError):
        study_harmonic_refinement(p, FIXTURE)


def test_corrupt_archive_does_not_publish(tmp_path):
    source = tmp_path/'source'
    shutil.copytree(FIXTURE, source)
    with (source/'native/model.dat').open('ab') as stream:
        stream.write(b'changed')
    with pytest.raises(ValueError):
        export_harmonic_refinement(request(), source, tmp_path/'never.json')
    assert not (tmp_path/'never.json').exists()


@pytest.mark.parametrize('identity', ['eigen_manifest_sha256', 'eigen_request_sha256', 'executable_sha256'])
def test_source_change_between_studies_rejected(monkeypatch, identity):
    import anvil.harmonic_refinement as module
    original = module.study_harmonic_sensitivity
    calls = 0
    def changed(*args):
        nonlocal calls
        result = original(*args)
        calls += 1
        if calls == 2:
            result[identity] = 'changed'
        return result
    monkeypatch.setattr(module, 'study_harmonic_sensitivity', changed)
    with pytest.raises(ValueError, match='identity changed'):
        study_harmonic_refinement(request(), FIXTURE)


def test_cli_success_failure_and_duplicate_keys(tmp_path, capsys):
    path = tmp_path/'request.json'
    path.write_text(request().model_dump_json())
    args = [str(path), str(FIXTURE), '--output', str(tmp_path/'out.json')]
    assert main(args) == 0
    assert 'local_sensitivity' in capsys.readouterr().out
    with pytest.raises(SystemExit) as exc:
        main(args)
    assert exc.value.code == 2
    path.write_text('{"windows": [], "windows": []}')
    with pytest.raises(SystemExit) as exc:
        main(args)
    assert exc.value.code == 2


def test_near_coincident_original_and_window_sample_refused():
    p = request()
    p.study.harmonic.frequencies_hz = [10., np.nextafter(40., 41.), 100.]
    with pytest.raises(ValueError, match='distinctly'):
        HarmonicRefinementRequest.model_validate(p.model_dump())


def test_refined_status_requires_both_acceptance_edges():
    result = study_harmonic_refinement(request(), FIXTURE)
    edges = [e for e in result['refined']['edges'] if e['acceptance']]
    assert {e['kind'] for e in edges} == {'modal', 'frequency'}
    assert result['criteria_met'] == all(e['passed'] for e in edges)
