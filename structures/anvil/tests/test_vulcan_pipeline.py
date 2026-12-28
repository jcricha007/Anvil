"""Input/failure lifecycle checks; native qualification is a separate opt-in run."""
import hashlib
import json
import threading
from pathlib import Path

import pytest
from anvil import vulcan_pipeline as pipeline


@pytest.mark.parametrize('options', [dict(clamp_x_min_m=.9, clamp_x_max_m=.8),
    dict(mach=float('nan')), dict(spatial_order=3), dict(fluid_ring_size_mm=0),
    dict(profile='pressure-proof'), dict(structural_heal_tolerance_m=.001)])
def test_study_rejects_invalid_or_obsolete_assumptions(options):
    with pytest.raises(ValueError): pipeline.VulcanStudy(**options)


def test_source_identity_must_match_exact_vulcan(tmp_path):
    path = tmp_path/'source.step'; path.write_text('ISO-10303-21; not the pinned geometry')
    with pytest.raises(ValueError): pipeline.validate_step(path)


@pytest.mark.parametrize('canceled', [False, True])
def test_failed_stages_preserve_inputs_and_never_claim_acceptance(tmp_path, monkeypatch, canceled):
    source = tmp_path/'source.step'; source.write_bytes(b'test-only CAD identity')
    monkeypatch.setattr(pipeline, 'validate_step', lambda p: Path(p))
    monkeypatch.setattr(pipeline, 'STEP_SHA256', hashlib.sha256(source.read_bytes()).hexdigest())
    calls = []
    def fail(*args, **kwargs):
        calls.append(args); raise RuntimeError('native mesh failed')
    monkeypatch.setattr(pipeline, '_execute', fail)
    event = threading.Event()
    if canceled: event.set()
    output = tmp_path/'run'
    with pytest.raises((RuntimeError, InterruptedError)):
        pipeline.run_vulcan(source, output, pipeline.VulcanStudy(), su2='unused', calculix='unused', cancel_event=event)
    state = json.loads((output/'acceptance.json').read_bytes())
    assert state['passed'] is False and state['status'] == ('canceled' if canceled else 'failed')
    assert (output/'source.step').read_bytes() == source.read_bytes()
    assert bool(calls) is not canceled
    assert not (output/'fea').exists()
    with pytest.raises(ValueError, match='did not complete'): pipeline.read_vulcan(output)
    before = (output/'acceptance.json').read_bytes()
    with pytest.raises(FileExistsError):
        pipeline.run_vulcan(source, output, pipeline.VulcanStudy(), su2='unused', calculix='unused')
    assert (output/'acceptance.json').read_bytes() == before


def test_assumptions_name_the_actual_model_and_discretization():
    a = pipeline.assumptions(pipeline.VulcanStudy())
    assert 'homogeneous' in a['structural_model'] and 'fixture' in a['restraints']
    assert 'unchanged' in a['geometry'] and 'quadratic' in a['interpolation']
    assert 'spatial order 1' in a['load_case'] and 'Mach 0.3' in a['load_case']
