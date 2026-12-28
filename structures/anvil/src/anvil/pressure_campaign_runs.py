"""Review and sequentially solve explicit WHISPER pressure load campaigns."""
import json
from pathlib import Path
import tempfile
from typing import Literal

from pydantic import Field, FiniteFloat, StrictBool, StrictStr, model_validator

from .models import Record
from .solids import SolidCase
from .cfd_transfer import _canonical, _digest, map_pressure, run_one_way, read_one_way_run
from .pressure_campaigns import _label, _draft_text, save_pressure_campaign
from .pressure_campaign_archives import bounded_json


class PressureCondition(Record):
    label: StrictStr = Field(min_length=1, max_length=80)
    source: StrictStr = Field(min_length=1, max_length=2048)
    marker: StrictStr = Field(default='aircraft', min_length=1, max_length=120)
    reference_pressure_pa: FiniteFloat = Field(default=101325., ge=0, le=1e9)
    allow_initially_converged: StrictBool = False

    @model_validator(mode='after')
    def text(self):
        _label(self.label)
        if any(ord(c) < 32 for c in self.source+self.marker):
            raise ValueError('Invalid pressure source/marker text.')
        return self


class PressureCampaignRequest(Record):
    format: Literal['anvil-pressure-campaign-request'] = 'anvil-pressure-campaign-request'
    schema_version: Literal[1] = 1
    name: StrictStr = Field(default='Pressure load campaign', min_length=1, max_length=120)
    case: SolidCase
    region: StrictStr = Field(min_length=1, max_length=120)
    mapping_options: dict | None = None
    conditions: list[PressureCondition] = Field(min_length=2, max_length=16)
    timeout_s: FiniteFloat = Field(default=600., gt=0, le=3600)

    @model_validator(mode='after')
    def common_model(self):
        from .curved_transfer import SurfaceTransferOptions
        from .shared_surface_transfer import OPTIONS
        _label(self.name)
        if self.case.forces or self.case.surface_loads:
            raise ValueError('Campaign base case must be unloaded; each CFD condition supplies its own pressures.')
        if self.region not in self.case.mesh.face_regions:
            raise ValueError('Unknown campaign pressure target region.')
        if len({_label(row.label).casefold() for row in self.conditions}) != len(self.conditions):
            raise ValueError('Campaign condition labels must be unique.')
        if self.mapping_options is not None and self.mapping_options != OPTIONS:
            SurfaceTransferOptions.model_validate(self.mapping_options)
        return self


def _check(cancel_event):
    def checkpoint():
        if cancel_event is not None and cancel_event.is_set():
            raise InterruptedError('Pressure campaign canceled.')
    return checkpoint


def _write(path, value):
    path = Path(path)
    temporary = path.with_suffix('.pending.json')
    temporary.write_bytes(_canonical(value))
    temporary.replace(path)


class RunDraftCondition(Record):
    label: StrictStr = Field(default='', max_length=80)
    source: StrictStr = Field(default='', max_length=2048)
    marker: StrictStr = Field(default='aircraft', max_length=120)
    reference_pressure_pa: StrictStr = Field(default='101325', max_length=80)
    allow_initially_converged: StrictBool = False


class RunDraft(Record):
    format: Literal['anvil-pressure-campaign-run-draft'] = 'anvil-pressure-campaign-run-draft'
    schema_version: Literal[1] = 1
    name: StrictStr = Field(default='Pressure load campaign', max_length=120)
    conditions: list[RunDraftCondition] = Field(default_factory=list, max_length=16)
    region: StrictStr = Field(default='CFD exterior', max_length=120)
    mapping: Literal['projected', 'shared-quadratic', 'planar-quadratic'] = 'projected'
    distance_mm: StrictStr = Field(default='1', max_length=80)
    output: StrictStr = Field(default='', max_length=2048)
    timeout_s: StrictStr = Field(default='600', max_length=80)


def validate_campaign_run_draft(value):
    result = RunDraft.model_validate(value).model_dump(mode='json')
    for key in ('name', 'region', 'distance_mm', 'output', 'timeout_s'):
        _draft_text(result[key])
    for condition in result['conditions']:
        for key in ('label', 'source', 'marker', 'reference_pressure_pa'): _draft_text(condition[key])
    return result


def prepare_pressure_campaign(request, output, *, cancel_event=None, progress=lambda state: None):
    """Capture and map every source before any native structural solve starts."""
    from whisper.pressure_exchange import export_pressure, inspect_pressure
    from whisper.models import ConvergenceCriteria
    request = PressureCampaignRequest.model_validate(request.model_dump(mode='json')
        if isinstance(request, PressureCampaignRequest) else request)
    checkpoint = _check(cancel_event); checkpoint()
    output = Path(output).absolute()
    if any(output.resolve().is_relative_to(Path(c.source).resolve()) for c in request.conditions):
        raise ValueError('Keep campaign output outside every original CFD source.')
    output.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix='pressure-campaign-preview-', dir=output))
    _write(folder/'request.json', request.model_dump(mode='json'))
    state = dict(format='anvil-pressure-campaign-preview', schema_version=1, status='preparing',
                 request_sha256=_digest(request.model_dump(mode='json')), conditions=[])
    try:
        for index, condition in enumerate(request.conditions, 1):
            checkpoint()
            source = Path(condition.source).absolute()
            criteria = None
            if (source/'pressure.json').is_file():
                old = inspect_pressure(source, checkpoint=checkpoint)
                criteria = ConvergenceCriteria.model_validate(old['criteria'])
                source = source/'source'
            packet = export_pressure(source, folder/f'pressure-{index:02d}', marker=condition.marker,
                reference_pressure_pa=condition.reference_pressure_pa, criteria=criteria,
                allow_initially_converged=condition.allow_initially_converged, checkpoint=checkpoint)
            _, audit = map_pressure(packet, request.case, request.region,
                                   mapping_options=request.mapping_options, checkpoint=checkpoint)
            state['conditions'].append(dict(label=condition.label, bundle=f'pressure-{index:02d}',
                pressure_sha256=_digest(packet), transfer=audit))
            _write(folder/'preview.json', state)
            progress(dict(stage='preview', directory=str(folder), completed=index, total=len(request.conditions)))
        checkpoint(); state['status'] = 'ready'
    except Exception as exc:
        state.update(status='canceled' if isinstance(exc, InterruptedError) else 'failed', error=str(exc))
        raise
    finally:
        _write(folder/'preview.json', state)
    return dict(directory=folder, request_sha256=state['request_sha256'],
                preview_sha256=_digest(state), conditions=state['conditions'])


def read_campaign_preview(directory, *, expected_request_sha256=None, expected_preview_sha256=None,
                          checkpoint=lambda: None):
    from whisper.pressure_exchange import inspect_pressure
    root = Path(directory)
    checkpoint()
    state = bounded_json(root/'preview.json', 4*1024**2)
    request = PressureCampaignRequest.model_validate(bounded_json(root/'request.json', 16*1024**2))
    digest = _digest(request.model_dump(mode='json'))
    if (set(state) != {'format', 'schema_version', 'status', 'request_sha256', 'conditions'}
            or state['format'] != 'anvil-pressure-campaign-preview' or state['schema_version'] != 1
            or state['status'] != 'ready' or digest != state['request_sha256']
            or expected_request_sha256 is not None and digest != expected_request_sha256
            or expected_preview_sha256 is not None and _digest(state) != expected_preview_sha256
            or len(state['conditions']) != len(request.conditions)):
        raise ValueError('Pressure campaign preview is incomplete or changed since review.')
    for index, (condition, recorded) in enumerate(zip(request.conditions, state['conditions']), 1):
        checkpoint()
        packet = inspect_pressure(root/f'pressure-{index:02d}', checkpoint=checkpoint)
        _, audit = map_pressure(packet, request.case, request.region,
                               mapping_options=request.mapping_options, checkpoint=checkpoint)
        expected = dict(label=condition.label, bundle=f'pressure-{index:02d}',
                        pressure_sha256=_digest(packet), transfer=audit)
        if recorded != expected or packet['marker'] != condition.marker or packet['reference_pressure_pa'] != condition.reference_pressure_pa:
            raise ValueError('Campaign pressure evidence does not replay from the reviewed conditions.')
    return request, state


def run_pressure_campaign(preview, output, *, expected_request_sha256, expected_preview_sha256,
                          executable=None, cancel_event=None, progress=lambda state: None):
    """Run sequential native FEA cases, stop at first failure, preserve evidence."""
    checkpoint = _check(cancel_event)
    request, review = read_campaign_preview(preview, expected_request_sha256=expected_request_sha256,
        expected_preview_sha256=expected_preview_sha256, checkpoint=checkpoint)
    output = Path(output).absolute()
    if output.resolve().is_relative_to(Path(preview).resolve()):
        raise ValueError('Keep campaign runs outside the reviewed pressure snapshot.')
    output.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix='pressure-campaign-run-', dir=output))
    _write(folder/'request.json', request.model_dump(mode='json'))
    state = dict(format='anvil-pressure-campaign-run', schema_version=1, status='running',
        request_sha256=review['request_sha256'], preview_sha256=_digest(review),
        conditions=[dict(label=c.label, status='pending') for c in request.conditions])
    _write(folder/'campaign-run.json', state)
    progress(dict(stage='solve', directory=str(folder), conditions=json.loads(json.dumps(state['conditions']))))
    sources = []
    try:
        for index, row in enumerate(review['conditions']):
            checkpoint()
            current = state['conditions'][index]; current['status'] = 'running'
            _write(folder/'campaign-run.json', state)
            progress(dict(stage='solve', directory=str(folder), conditions=json.loads(json.dumps(state['conditions']))))
            try:
                archive = run_one_way(Path(preview)/row['bundle'], request.case, request.region, folder/'cases',
                    mapping_options=request.mapping_options, executable=executable, timeout_s=request.timeout_s,
                    cancel_event=cancel_event, expected_pressure_sha256=row['pressure_sha256'],
                    expected_case_sha256=row['transfer']['source_case_sha256'])
                read_one_way_run(archive, checkpoint=checkpoint)
                current.update(status='verified', directory=str(archive.relative_to(folder)),
                               pressure_sha256=row['pressure_sha256'])
                sources.append(dict(label=row['label'], directory=str(archive)))
            except Exception as exc:
                current.update(status='canceled' if isinstance(exc, InterruptedError) or
                    cancel_event is not None and cancel_event.is_set() else 'failed', error=str(exc))
                if getattr(exc, 'directory', None): current['retained_failure'] = str(exc.directory)
                raise
            finally:
                _write(folder/'campaign-run.json', state)
                progress(dict(stage='solve', directory=str(folder), conditions=json.loads(json.dumps(state['conditions']))))
        checkpoint()
        portable = save_pressure_campaign(request.name, sources, folder/'portable', checkpoint=checkpoint)
        state.update(status='verified', campaign=str(portable.relative_to(folder)))
    except Exception as exc:
        state.update(status='canceled' if isinstance(exc, InterruptedError) or
            cancel_event is not None and cancel_event.is_set() else 'failed', error=str(exc))
        raise
    finally:
        _write(folder/'campaign-run.json', state)
    return dict(directory=folder, campaign=portable, conditions=state['conditions'])
