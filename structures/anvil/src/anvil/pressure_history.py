"""Captured steady CFD force patterns with explicitly prescribed load histories.

The pattern is a dead nodal force in the reference frame. It does not follow a
deformed surface and is not a transient CFD solution or an aeroelastic coupling.
"""
import json
import tempfile
from pathlib import Path
from typing import Annotated, Literal

import numpy as np
from pydantic import Field, FiniteFloat, StrictInt, TypeAdapter

from .models import Record
from .solids import SolidCase, applied_forces
from .cfd_transfer import _canonical, _digest, read_one_way_run
from .io import case_digest

SCOPE = ('Steady CFD pressure converted to a fixed reference-frame nodal force pattern; '
         'user-prescribed scalar loading, not transient CFD or follower pressure. '
         'Original material and restraints are retained. No aeroelastic feedback.')

DRAFT_FIELD_LIMITS = dict(source=4096, output=4096, executable=4096, factors=8192,
    scale=80, density=80, modes=80, damping=80, dt=80, increment=80, timeout=80)


def validate_pressure_history_draft(value):
    """Bounded editable text only; a restored reference always needs fresh replay."""
    if (not isinstance(value, dict) or set(value) != {'kind', 'version', 'analysis', 'fields'}
            or value['kind'] != 'pressure_history_draft' or type(value['version']) is not int
            or value['version'] != 1 or not isinstance(value['analysis'], str)
            or value['analysis'] not in {'nonlinear', 'forced'}
            or not isinstance(value['fields'], dict) or value['fields'].keys() != DRAFT_FIELD_LIMITS.keys()
            or any(not isinstance(value['fields'][key], str) or len(value['fields'][key]) > limit
                   or '\x00' in value['fields'][key] for key, limit in DRAFT_FIELD_LIMITS.items())):
        raise ValueError('Unsupported pressure-history draft.')
    return dict(kind=value['kind'], version=1, analysis=value['analysis'], fields=dict(value['fields']))


class NonlinearPressureSettings(Record):
    analysis: Literal['nonlinear'] = 'nonlinear'
    force_scale: FiniteFloat = Field(default=1., gt=0, le=1e6)
    initial_increment: FiniteFloat = Field(default=.1, gt=0, le=1)
    maximum_increment: FiniteFloat = Field(default=.1, gt=0, le=1)
    timeout_s: FiniteFloat = Field(default=300, gt=0, le=3600)


class DynamicPressureSettings(Record):
    analysis: Literal['forced'] = 'forced'
    force_scale: FiniteFloat = Field(default=1., gt=0, le=1e6)
    density_kg_m3: FiniteFloat = Field(default=2700., gt=0, le=1e6)
    modes: StrictInt = Field(default=6, ge=1, le=20)
    damping_ratio: FiniteFloat = Field(default=.02, ge=0, le=.5)
    dt_s: FiniteFloat = Field(default=.0002, ge=1e-9, le=10)
    load_factors: list[FiniteFloat] = Field(default_factory=lambda: [0., .5, 1., .5, 0.], min_length=3, max_length=301)
    timeout_s: FiniteFloat = Field(default=300, gt=0, le=3600)


Settings = Annotated[NonlinearPressureSettings | DynamicPressureSettings, Field(discriminator='analysis')]


def settings_from(value):
    return TypeAdapter(Settings).validate_python(value.model_dump() if isinstance(value, Record) else value)


def request_from_source(loaded, settings):
    """Build the existing solver request; it retains every existing solver gate."""
    settings = settings_from(settings)
    if loaded['result'].get('passed') is not True:
        raise ValueError('A pressure history requires a verified source structural run.')
    source = loaded['case']
    pattern = applied_forces(source) * settings.force_scale
    if not np.isfinite(pattern).all() or not np.any(pattern):
        raise ValueError('Pressure history requires a finite nonzero force pattern.')
    data = source.model_dump(mode='json')
    data['forces'] = [dict(node=i, force_n=row.tolist()) for i, row in enumerate(pattern) if np.any(row)]
    data['surface_loads'] = []
    case = SolidCase.model_validate(data)
    if isinstance(settings, NonlinearPressureSettings):
        from .solid_nonlinear import SolidNonlinearRequest
        return SolidNonlinearRequest(case=case, initial_increment=settings.initial_increment,
            maximum_increment=settings.maximum_increment, timeout_s=settings.timeout_s)
    from .forced_dynamics import ForcedDynamicsRequest
    return ForcedDynamicsRequest(case=case, density_kg_m3=settings.density_kg_m3,
        modes=settings.modes, damping_ratio=settings.damping_ratio, dt_s=settings.dt_s,
        load_factors=settings.load_factors, timeout_s=settings.timeout_s)


def preview_pressure_history(source, settings, *, checkpoint=lambda: None):
    from .pressure_campaign_archives import evidence_digest
    checkpoint()
    loaded = read_one_way_run(source, checkpoint=checkpoint)
    settings = settings_from(settings)
    request = request_from_source(loaded, settings)
    force = applied_forces(request.case)
    packet, audit = loaded['pressure'], loaded['transfer']
    preview = dict(source_evidence_sha256=evidence_digest(loaded), settings=settings.model_dump(mode='json'),
        request_sha256=case_digest(request), request=request, scope=SCOPE,
        pressure_sha256=audit['pressure_sha256'], source_run_id=packet['source_run_id'],
        source_execution_sha256=packet['source_execution_sha256'],
        original_mapped_case_sha256=audit['mapped_case_sha256'],
        scaled_force_n=force.sum(axis=0).tolist(),
        scaled_moment_nm=np.cross(np.asarray(request.case.mesh.nodes), force).sum(axis=0).tolist(),
        support_count=len(request.case.supports))
    checkpoint()
    return preview


def _write(path, value):
    path = Path(path)
    pending = path.with_name(path.name+'.pending')
    pending.write_bytes(_canonical(value))
    pending.replace(path)


def prepare_pressure_history(source, settings, output, *, expected_source_sha256, checkpoint=lambda: None):
    """Capture the reviewed source and immutable recipe before any native launch."""
    from .pressure_campaign_archives import snapshot_pressure_run, evidence_digest
    if not isinstance(expected_source_sha256, str) or len(expected_source_sha256) != 64:
        raise ValueError('Preview and pin a verified pressure source before preparing a history.')
    settings = settings_from(settings)
    checkpoint()
    parent = Path(output).resolve()
    original = Path(source).resolve()
    if parent == original or original in parent.parents:
        raise ValueError('Write pressure histories outside the immutable source archive.')
    parent.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix='pressure-history-', dir=parent))
    state = dict(format='anvil-pressure-history', schema_version=1, status='capturing', passed=False)
    _write(folder/'history.json', state)
    try:
        snapshot_pressure_run(source, folder/'source', expected_evidence_sha256=expected_source_sha256, checkpoint=checkpoint)
        loaded = read_one_way_run(folder/'source', checkpoint=checkpoint)
        if evidence_digest(loaded) != expected_source_sha256:
            raise ValueError('Pressure source changed after preview.')
        request = request_from_source(loaded, settings)
        recipe = dict(format='anvil-pressure-history-recipe', schema_version=1, scope=SCOPE,
            settings=settings.model_dump(mode='json'), source_evidence_sha256=expected_source_sha256,
            pressure_sha256=loaded['transfer']['pressure_sha256'],
            source_run_id=loaded['pressure']['source_run_id'], source_execution_sha256=loaded['pressure']['source_execution_sha256'],
            request_sha256=case_digest(request))
        _write(folder/'recipe.json', recipe)
        _write(folder/'request.json', request.model_dump(mode='json'))
        checkpoint()
        state.update(status='prepared', recipe_sha256=_digest(recipe), request_sha256=case_digest(request))
        _write(folder/'history.json', state)
        return folder
    except Exception as exc:
        state.update(status='canceled' if isinstance(exc, InterruptedError) else 'failed', error=str(exc))
        _write(folder/'history.json', state)
        raise


def read_pressure_history(directory, *, checkpoint=lambda: None, _running=False):
    from whisper.captured_project_setup import _read, _no_link_path
    from .pressure_campaign_archives import evidence_digest
    root = Path(directory); _no_link_path(root); checkpoint()
    state = json.loads(_read(root/'history.json', 65536))
    statuses = ('prepared', 'verified', 'running') if _running else ('prepared', 'verified')
    if (state.get('format') != 'anvil-pressure-history' or state.get('schema_version') != 1
            or state.get('status') not in statuses or 'error' in state):
        raise ValueError('Pressure-history archive is incomplete, failed or canceled.')
    recipe = json.loads(_read(root/'recipe.json', 65536))
    if (recipe.get('format') != 'anvil-pressure-history-recipe' or recipe.get('schema_version') != 1
            or recipe.get('scope') != SCOPE or state.get('recipe_sha256') != _digest(recipe)):
        raise ValueError('Pressure-history recipe identity mismatch.')
    source = read_one_way_run(root/'source', checkpoint=checkpoint)
    if (evidence_digest(source) != recipe.get('source_evidence_sha256')
            or source['transfer']['pressure_sha256'] != recipe.get('pressure_sha256')
            or source['pressure']['source_run_id'] != recipe.get('source_run_id')
            or source['pressure']['source_execution_sha256'] != recipe.get('source_execution_sha256')):
        raise ValueError('Pressure-history CFD source identity mismatch.')
    request = request_from_source(source, recipe['settings'])
    if (json.loads(_read(root/'request.json', 128*1024**2)) != request.model_dump(mode='json')
            or state.get('request_sha256') != case_digest(request)
            or recipe.get('request_sha256') != case_digest(request)):
        raise ValueError('Pressure-history derived request does not replay.')
    result = None
    if state['status'] == 'verified' or (_running and (root/'analysis').exists()):
        if recipe['settings']['analysis'] == 'nonlinear':
            from .nonlinear_archives import read_nonlinear_run as read
        else:
            from .forced_dynamics_archives import read_forced_run as read
        checkpoint()
        result = read(root/'analysis')
        if case_digest(result['request']) != case_digest(request) or result['result'].get('passed') is not True:
            raise ValueError('Pressure-history native result is not bound to the captured request.')
        if state['status'] == 'verified' and (state.get('passed') is not True or state.get('native_report_sha256') != _digest(result['report'])):
            raise ValueError('Pressure-history native result identity mismatch.')
    elif state.get('passed') is not False:
        raise ValueError('Prepared pressure history cannot claim native acceptance.')
    checkpoint()
    return dict(directory=root, request=request, source=source, recipe=recipe, state=state, native=result)


def run_pressure_history(source, settings, output, *, expected_source_sha256, executable=None, cancel_event=None):
    def checkpoint():
        if cancel_event is not None and cancel_event.is_set():
            raise InterruptedError('Pressure-history task canceled.')
    folder = prepare_pressure_history(source, settings, output,
        expected_source_sha256=expected_source_sha256, checkpoint=checkpoint)
    prepared = read_pressure_history(folder, checkpoint=checkpoint)
    state = prepared['state']; state['status'] = 'running'
    _write(folder/'history.json', state)
    try:
        if prepared['recipe']['settings']['analysis'] == 'nonlinear':
            from .solid_nonlinear import solve_nonlinear as solve
        else:
            from .forced_dynamics_native import solve_forced_dynamics as solve
        checkpoint()
        native = solve(prepared['request'], folder, executable=executable, cancel_event=cancel_event)
        native.rename(folder/'analysis')
        checked = read_pressure_history(folder, checkpoint=checkpoint, _running=True)
        checkpoint()
        state.update(status='verified', passed=True, native_report_sha256=_digest(checked['native']['report']))
    except Exception as exc:
        state.update(status='canceled' if isinstance(exc, InterruptedError) or (cancel_event is not None and cancel_event.is_set()) else 'failed', passed=False, error=str(exc))
        raise
    finally:
        _write(folder/'history.json', state)
    return folder
