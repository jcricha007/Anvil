"""Reusable pressure campaigns with portable, independently replayed evidence."""
from pathlib import Path
import tempfile
from typing import Literal
from uuid import uuid4

from pydantic import Field, StrictInt, StrictStr, field_validator, model_validator

from .cfd_transfer import _canonical, _digest
from .models import Record
from .pressure_envelopes import compare_pressure_cases, MAX_CASES
from .pressure_campaign_archives import (bounded_json, inventory, snapshot_pressure_run,
                                        MAX_CAMPAIGN_FILES, MAX_TOTAL_BYTES)

HASH = r'^[0-9a-f]{64}$'


def _label(value):
    value = value.strip()
    if not value or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError('Use a nonempty printable campaign/case label.')
    return value


class CampaignSource(Record):
    label: StrictStr = Field(min_length=1, max_length=80)
    directory: StrictStr = Field(min_length=1, max_length=2048)
    evidence_sha256: StrictStr | None = Field(default=None, pattern=HASH)
    _printable = field_validator('label')(_label)

    @field_validator('directory')
    @classmethod
    def path_text(cls, value):
        if any(ord(c) < 32 for c in value): raise ValueError('Invalid source path text.')
        return value


def _draft_text(value):
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError('Draft fields must contain printable text.')
    return value


class CampaignDraftCase(Record):
    label: StrictStr = Field(default='', max_length=80)
    directory: StrictStr = Field(default='', max_length=2048)
    evidence_sha256: StrictStr | None = Field(default=None, pattern=HASH)
    _printable = field_validator('label', 'directory')(_draft_text)


class CampaignDraft(Record):
    format: Literal['anvil-pressure-campaign-draft'] = 'anvil-pressure-campaign-draft'
    schema_version: Literal[1] = 1
    name: StrictStr = Field(default='Pressure campaign', max_length=120)
    cases: list[CampaignDraftCase] = Field(default_factory=list, max_length=MAX_CASES)
    _printable = field_validator('name')(_draft_text)


def validate_campaign_draft(value):
    """Plain bounded JSON for a host snapshot; paths are external references.

    A draft stores no result fields or successful replay state. Opening it only
    restores authoring inputs. Missing or changed evidence must be resolved by
    independent replay before a result can be shown or saved as a campaign.
    """
    return CampaignDraft.model_validate(value).model_dump(mode='json')


class CampaignMember(Record):
    sha256: StrictStr = Field(pattern=HASH)
    bytes: StrictInt = Field(ge=0, le=512*1024**2)


class PortableCase(Record):
    label: StrictStr = Field(min_length=1, max_length=80)
    directory: StrictStr = Field(pattern=r'^cases/[0-9]{2}$')
    evidence_sha256: StrictStr = Field(pattern=HASH)
    _printable = field_validator('label')(_label)


class CampaignManifest(Record):
    format: Literal['anvil-pressure-campaign'] = 'anvil-pressure-campaign'
    schema_version: Literal[1] = 1
    name: StrictStr = Field(min_length=1, max_length=120)
    mesh_sha256: StrictStr = Field(pattern=HASH)
    cases: list[PortableCase] = Field(min_length=2, max_length=MAX_CASES)
    files: dict[str, CampaignMember] = Field(min_length=1, max_length=MAX_CAMPAIGN_FILES)
    _printable = field_validator('name')(_label)

    @model_validator(mode='after')
    def inventory_matches_cases(self):
        expected = [f'cases/{i:02d}' for i in range(1, len(self.cases)+1)]
        if [case.directory for case in self.cases] != expected:
            raise ValueError('Campaign cases must retain their contiguous ordered directories.')
        if len({case.label.casefold() for case in self.cases}) != len(self.cases):
            raise ValueError('Campaign case labels must be unique.')
        from .pressure_campaign_archives import safe_relative
        for name in self.files:
            safe_relative(name)
            if not any(name.startswith(prefix+'/') for prefix in expected):
                raise ValueError('Unexpected campaign evidence location.')
        if sum(member.bytes for member in self.files.values()) > MAX_TOTAL_BYTES:
            raise ValueError('Campaign evidence exceeds the shared total storage budget.')
        return self


def review_campaign_sources(sources, *, checkpoint=lambda: None):
    """Resolve current fields while honoring any previous relocation-stable pins."""
    entries = [CampaignSource.model_validate(source) for source in sources]
    comparison = compare_pressure_cases([dict(label=s.label, directory=s.directory) for s in entries],
                                        checkpoint=checkpoint)
    stable_pins = []
    for source, case, old_pin in zip(comparison['sources'], comparison['cases'], comparison['pins']):
        checkpoint()
        report = bounded_json(Path(source['directory'])/'solid/run.json', 128*1024)
        # Detect a native report changed after comparison, before recording its
        # path-independent identity. The reader already replayed all native files.
        if _digest(dict(source=source, transfer=case['transfer'], native_report=report)) != old_pin:
            raise ValueError('Pressure source changed after campaign replay.')
        stable_pins.append(_digest(dict(transfer=case['transfer'], native_report=report)))
    for source, pin in zip(entries, stable_pins):
        if source.evidence_sha256 is not None and source.evidence_sha256 != pin:
            raise ValueError(f'Campaign evidence changed: {source.label}. Explicitly replace the case to adopt new evidence.')
    comparison['campaign_sources'] = [dict(**source, evidence_sha256=pin)
        for source, pin in zip(comparison['sources'], stable_pins)]
    return comparison


def save_pressure_campaign(name, sources, output, *, checkpoint=lambda: None, return_review=False):
    """Publish a new immutable campaign only after replaying every copied case."""
    from whisper.captured_project_setup import _no_link_path, _publish_no_replace
    draft = CampaignDraft(name=name, cases=sources)
    name = _label(draft.name)
    comparison = review_campaign_sources([s.model_dump(mode='json') for s in draft.cases], checkpoint=checkpoint)
    sources = comparison['campaign_sources']
    mesh_sha256 = comparison['mesh_sha256']
    del comparison
    output = Path(output).absolute()
    for source in sources:
        if output.resolve().is_relative_to(Path(source['directory']).resolve()):
            raise ValueError('Save the campaign outside its source evidence directories.')
    output.mkdir(parents=True, exist_ok=True); _no_link_path(output); checkpoint()
    stage = Path(tempfile.mkdtemp(prefix='.pressure-campaign-', dir=output))
    cases, files, total = [], {}, 0
    for index, source in enumerate(sources, 1):
        checkpoint()
        relative = f'cases/{index:02d}'
        snapshot = snapshot_pressure_run(source['directory'], stage/relative,
            expected_evidence_sha256=source['evidence_sha256'], checkpoint=checkpoint)
        cases.append(dict(label=source['label'], directory=relative,
                          evidence_sha256=snapshot['evidence_sha256']))
        for member_name, member in snapshot['files'].items():
            files[relative+'/'+member_name] = member; total += member['bytes']
        if len(files) > MAX_CAMPAIGN_FILES or total > MAX_TOTAL_BYTES:
            raise ValueError('Campaign snapshot exceeds the shared file/byte budget.')
    manifest = CampaignManifest(name=name, mesh_sha256=mesh_sha256, cases=cases, files=files)
    checkpoint()
    (stage/'campaign.json').write_bytes(_canonical(manifest.model_dump(mode='json')))
    # Reopening validates the entire recorded inventory, material/mesh match,
    # source identities and native numerical evidence, without original folders.
    verified = read_pressure_campaign(stage, checkpoint=checkpoint)
    checkpoint()
    final = output/('pressure-campaign-'+uuid4().hex[:12])
    _publish_no_replace(stage, final)
    if return_review:
        # Relocate display/export references after atomic publication. All
        # evidence was independently replayed in the same immutable directory.
        for index, case in enumerate(verified['cases']):
            source = dict(label=case['label'], directory=str(final/f'cases/{index+1:02d}'))
            report = bounded_json(Path(source['directory'])/'solid/run.json', 128*1024)
            pin = _digest(dict(source=source, transfer=case['transfer'], native_report=report))
            verified['sources'][index] = source
            verified['pins'][index] = pin
            verified['campaign_sources'][index]['directory'] = source['directory']
            case.update(directory=source['directory'], evidence_sha256=pin)
        verified['campaign_directory'] = str(final)
        return verified
    return final


def read_pressure_campaign(directory, *, checkpoint=lambda: None):
    root = Path(directory).absolute()
    checkpoint()
    manifest = CampaignManifest.model_validate(bounded_json(root/'campaign.json', 8*1024**2))
    files = inventory(root, max_files=MAX_CAMPAIGN_FILES+1, checkpoint=checkpoint)
    files.pop('campaign.json', None)
    if files != {name: item.model_dump(mode='json') for name, item in manifest.files.items()}:
        raise ValueError('Campaign inventory or evidence checksum mismatch.')
    sources = [dict(label=c.label, directory=str(root/c.directory), evidence_sha256=c.evidence_sha256)
               for c in manifest.cases]
    comparison = review_campaign_sources(sources, checkpoint=checkpoint)
    if comparison['mesh_sha256'] != manifest.mesh_sha256:
        raise ValueError('Campaign structural mesh identity mismatch.')
    comparison['campaign_name'] = manifest.name
    comparison['campaign_directory'] = str(root)
    return comparison
