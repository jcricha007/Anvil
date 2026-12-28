"""Explicit, source-bound allowables and proportional linear stress assessments.

No material database, implicit strength, qualification inference, stress averaging,
or nonlinear extrapolation enters this module. Tensor order is xx, yy, zz, xy, xz, yz.
"""
from hashlib import sha256
from typing import Literal

import numpy as np
from pydantic import Field, FiniteFloat, field_validator, model_validator

from .models import Record, CaseError
from .composite_laminates import canonical

SOURCE_KINDS = ('solid', 'shell', 'laminate_section', 'airframe_shell', 'layered_composite')
SCOPE = ('Proportional linear elastic stress screening against user-declared allowables; '
         'unaveraged integration points or laminate section ply faces. No buckling, '
         'fatigue, progressive damage, delamination model, nonlinear collapse, '
         'bond/fastener strength, or aircraft qualification. Reserve factors are '
         'algebraic stress thresholds, not predictions beyond the source model validity. '
         'Composite screening uses noninteracting maximum stress at the first ply threshold, '
         'without redistribution or stress-component interaction.')
ISO_KEYS = ('von_mises_yield', 'principal_tension', 'principal_compression', 'maximum_shear')
PLANE_KEYS = ('tension_1', 'compression_1', 'tension_2', 'compression_2', 'shear_12')
SPACE_KEYS = (*PLANE_KEYS, 'tension_3', 'compression_3', 'shear_13', 'shear_23')


def digest(value):
    return sha256(canonical(value)).hexdigest()


class StrengthEnvironment(Record):
    temperature_k: FiniteFloat = Field(gt=0, le=5000)
    condition: str = Field(min_length=1, max_length=500)

    @field_validator('temperature_k', mode='before')
    @classmethod
    def numeric_temperature(cls, value):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError('Temperature must be an explicit numeric value in K.')
        return value


class AllowablesCard(Record):
    kind: Literal['isotropic', 'orthotropic_plane_stress', 'orthotropic_3d']
    material_sha256: str = Field(pattern='^[a-f0-9]{64}$')
    units: Literal['Pa']
    source: str = Field(min_length=1, max_length=1000)
    revision: str = Field(min_length=1, max_length=200)
    environment: StrengthEnvironment
    qualification: Literal['unqualified', 'user_declared_qualified']
    qualification_basis: str = Field(min_length=1, max_length=1000)
    values_pa: dict[str, FiniteFloat] = Field(min_length=1, max_length=9)

    @field_validator('values_pa', mode='before')
    @classmethod
    def numeric_strengths(cls, values):
        if not isinstance(values, dict) or any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in values.values()):
            raise ValueError('Every allowable must be an explicit numeric value in Pa.')
        return values

    @model_validator(mode='after')
    def meaningful(self):
        for value in (self.source, self.revision, self.qualification_basis,
                      self.environment.condition):
            if not value.strip(): raise ValueError('Allowables provenance must contain explicit text.')
        keys = set(self.values_pa)
        if self.kind == 'isotropic':
            if not keys <= set(ISO_KEYS): raise ValueError('Unsupported isotropic criterion.')
        elif keys != set(PLANE_KEYS if self.kind == 'orthotropic_plane_stress' else SPACE_KEYS):
            raise ValueError('Maximum-stress cards require every sign-dependent normal and shear allowable.')
        if any(value <= 0 or value > 1e15 for value in self.values_pa.values()):
            raise ValueError('Every allowable is an explicit positive magnitude in Pa, at most 1e15 Pa.')
        return self


class StrengthRequest(Record):
    schema_version: Literal['1.0'] = '1.0'
    kind: Literal['strength_assessment'] = 'strength_assessment'
    name: str = Field(min_length=1, max_length=160)
    source_kind: Literal['solid', 'shell', 'laminate_section', 'airframe_shell', 'layered_composite']
    source_case_sha256: str = Field(pattern='^[a-f0-9]{64}$')
    source_evidence_sha256: str = Field(pattern='^[a-f0-9]{64}$')
    load_factor: FiniteFloat = Field(gt=0, le=1e6)
    environment: StrengthEnvironment
    cards: dict[str, AllowablesCard] = Field(min_length=1, max_length=256)

    @field_validator('load_factor', mode='before')
    @classmethod
    def numeric_factor(cls, value):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError('Load factor must be an explicit numeric value.')
        return value

    @model_validator(mode='after')
    def card_environment(self):
        if any(card.environment != self.environment for card in self.cards.values()):
            raise ValueError('Every allowable card must explicitly match the assessment environment.')
        if any(not key.strip() or len(key) > 200 for key in self.cards):
            raise ValueError('Material IDs must be nonempty and at most 200 characters.')
        return self


def stress_demands(stress, kind):
    """Nonnegative criterion demands; compression strengths are positive magnitudes."""
    s = np.asarray(stress, float)
    if s.ndim != 2 or s.shape[1] != 6 or not len(s) or not np.isfinite(s).all():
        raise CaseError('Expected finite unaveraged six-component stress rows.')
    if kind == 'isotropic':
        tensor = s[:, [0, 3, 4, 3, 1, 5, 4, 5, 2]].reshape(-1, 3, 3)
        principal = np.linalg.eigvalsh(tensor)
        # hypot avoids overflow/underflow from squaring physical stresses.
        vm_components = np.column_stack(((s[:, 0]-s[:, 1])/np.sqrt(2),
            (s[:, 1]-s[:, 2])/np.sqrt(2), (s[:, 2]-s[:, 0])/np.sqrt(2),
            np.sqrt(3)*s[:, 3:]))
        return dict(von_mises_yield=np.hypot.reduce(vm_components, axis=1),
            principal_tension=np.maximum(principal[:, 2], 0),
            principal_compression=np.maximum(-principal[:, 0], 0),
            maximum_shear=(principal[:, 2]-principal[:, 0])/2)
    if kind not in ('orthotropic_plane_stress', 'orthotropic_3d'):
        raise CaseError('Unsupported allowable criterion.')
    if kind == 'orthotropic_plane_stress' and np.any(s[:, [2, 4, 5]] != 0):
        raise CaseError('A plane-stress allowable card cannot omit transverse stresses.')
    values = {}
    for index in range(2 if kind == 'orthotropic_plane_stress' else 3):
        values['tension_'+str(index+1)] = np.maximum(s[:, index], 0)
        values['compression_'+str(index+1)] = np.maximum(-s[:, index], 0)
    values['shear_12'] = abs(s[:, 3])
    if kind == 'orthotropic_3d':
        values.update(shear_13=abs(s[:, 4]), shear_23=abs(s[:, 5]))
    return values


def assess_strength(request, source, *, checkpoint=lambda: None):
    """Evaluate all retained locations, recording a governing location for each mode."""
    request = StrengthRequest.model_validate(request.model_dump(mode='json'))
    if (request.source_kind != source.kind or request.source_case_sha256 != source.case_sha256
            or request.source_evidence_sha256 != source.evidence_sha256):
        raise CaseError('Assessment source identity differs from the checked run used to author these cards.')
    if set(request.cards) != set(source.materials):
        raise CaseError('Supply exactly one authored allowable card for every source material assignment.')
    rows = []
    identifiers = np.asarray(source.material_ids)
    for material_id in sorted(request.cards):
        card = request.cards[material_id]
        checkpoint()
        metadata = source.materials[material_id]
        if card.material_sha256 != metadata['sha256'] or card.kind != metadata['kind']:
            raise CaseError('Allowable card kind/elastic material binding does not match: '+material_id)
        selection = np.flatnonzero(identifiers == material_id)
        # Bound intermediates; check cancellation between batches even for large solids.
        envelopes = {key: (-1., None) for key in card.values_pa}
        for begin in range(0, len(selection), 4096):
            checkpoint()
            chosen = selection[begin:begin+4096]
            scaled = source.stress[chosen]*request.load_factor
            if not np.isfinite(scaled).all(): raise CaseError('Factored stresses exceed the finite numeric range.')
            demands = stress_demands(scaled, card.kind)
            for criterion in card.values_pa:
                local = int(np.argmax(demands[criterion]))
                demand = float(demands[criterion][local])
                if demand > envelopes[criterion][0]: envelopes[criterion] = (demand, int(chosen[local]))
        for criterion in sorted(card.values_pa):
            allowable = card.values_pa[criterion]
            demand, index = envelopes[criterion]
            if index is None: raise CaseError('Source material assignment has no stress samples.')
            utilization = demand/allowable
            factor = allowable/demand if demand else None
            total = request.load_factor*factor if factor is not None else None
            if not np.isfinite([demand, utilization, *([] if factor is None else [factor, total])]).all():
                raise CaseError('Stress ratio exceeds the finite numeric range.')
            rows.append(dict(material_id=material_id, criterion=criterion, allowable_pa=allowable,
                factored_demand_pa=demand, utilization=utilization, reserve_factor=factor,
                margin=None if factor is None else factor-1, threshold_total_load_factor=total,
                reserve_factor_state='zero_demand_unbounded' if factor is None else 'finite',
                location=source.location(index),
                source_stress_pa=source.stress[index].tolist(),
                qualification=card.qualification, qualification_basis=card.qualification_basis,
                allowable_source=card.source, allowable_revision=card.revision))
    governing = max(rows, key=lambda row: row['utilization'])
    checkpoint()
    return dict(schema_version='1.0', kind='strength_assessment_result', units='SI',
        request_sha256=digest(request.model_dump(mode='json')),
        source_kind=source.kind, source_case_sha256=source.case_sha256,
        source_evidence_sha256=source.evidence_sha256, scope=SCOPE,
        qualification='All material qualification labels are user declarations, not verified by ANVIL.',
        environment=request.environment.model_dump(mode='json'), environment_basis='user-declared applicability',
        load_factor=request.load_factor,
        convention='Factored stress = load_factor * source stress; reserve_factor is an additional positive proportional multiplier; margin = reserve_factor - 1. Zero demand has null factor/margin, never infinity.',
        stress_components=['11/xx', '22/yy', '33/zz', '12/xy', '13/xz', '23/yz'],
        sample_count=len(source.stress), material_count=len(source.materials),
        material_models={key: card.kind for key, card in request.cards.items()},
        status='allowable_exceeded' if governing['utilization'] > 1 else 'within_declared_allowables',
        governing=governing, criteria=rows)


def request_template(source):
    """Editable, deliberately incomplete template: never invent allowable values."""
    cards = {}
    for key, material in source.materials.items():
        names = (ISO_KEYS if material['kind'] == 'isotropic' else
                 PLANE_KEYS if material['kind'] == 'orthotropic_plane_stress' else SPACE_KEYS)
        cards[key] = dict(kind=material['kind'], material_sha256=material['sha256'], units='Pa',
            source='', revision='', environment=dict(temperature_k=None, condition=''),
            qualification='unqualified', qualification_basis='', values_pa={name: None for name in names})
    return dict(schema_version='1.0', kind='strength_assessment', name='Strength assessment',
        source_kind=source.kind, source_case_sha256=source.case_sha256,
        source_evidence_sha256=source.evidence_sha256, load_factor=1.,
        environment=dict(temperature_k=None, condition=''), cards=cards)
