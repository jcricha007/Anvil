"""Classical laminate sections with explicit engineering-shear conventions.

This is a local constitutive calculation, not a plate/shell boundary-value solve.
See docs/COMPOSITE_LAMINATES.md for references, assumptions and benchmarks.
"""
from hashlib import sha256
from math import cos, sin, radians
from typing import Annotated, Literal

import numpy as np
from pydantic import Field, FiniteFloat, model_validator

from .models import CaseError, Record

CHECK_TOLERANCE = 1e-9
MAX_PLIES = 256
SCOPE = ('Linear elastic plane-stress classical laminate section; perfectly bonded thin plies. '
         'No transverse shear, interlaminar stress, thermal strain, failure criterion, '
         'buckling or aircraft strength assessment.')
CONVENTIONS = dict(stack='First ply at negative z; last ply at positive z; midplane z=0.',
    angle='Positive angle rotates the ply 1/fiber axis counterclockwise from section x about +z.',
    strain='[epsilon_x, epsilon_y, gamma_xy]; engineering shear gamma_xy=2*epsilon_xy.',
    curvature='[kappa_x, kappa_y, kappa_xy]; epsilon(z)=epsilon_0+z*kappa, engineering twist.',
    resultants='[Nx, Ny, Nxy] in N/m and [Mx, My, Mxy] in N = integral(z*sigma dz).')


class PlyMaterial(Record):
    name: str = Field(min_length=1, max_length=160)
    source: str = Field(min_length=1, max_length=500)
    e1_pa: FiniteFloat = Field(gt=0, le=1e15)
    e2_pa: FiniteFloat = Field(gt=0, le=1e15)
    g12_pa: FiniteFloat = Field(gt=0, le=1e15)
    nu12: FiniteFloat = Field(ge=-100, le=100)
    density_kg_m3: FiniteFloat | None = Field(default=None, gt=0, le=1e6)

    @model_validator(mode='after')
    def stable(self):
        if 1-self.nu12**2*self.e2_pa/self.e1_pa <= 1e-8:
            raise ValueError('Ply constants do not define a stable plane-stress compliance.')
        return self


class LaminatePly(Record):
    material: str = Field(min_length=1, max_length=80)
    thickness_m: FiniteFloat = Field(ge=1e-7, le=1)
    angle_deg: FiniteFloat = Field(ge=-180, le=180)


class LaminateSource(Record):
    kind: Literal['coreweave-flat-candidate'] = 'coreweave-flat-candidate'
    study_utf8: str = Field(max_length=512*1024)
    study_sha256: str = Field(pattern='^[0-9a-f]{64}$')
    zone_id: str = Field(min_length=1, max_length=160)
    load_case_id: str = Field(min_length=1, max_length=160)
    role: Literal['origin only; current editable section is independently identified'] = 'origin only; current editable section is independently identified'

    @model_validator(mode='after')
    def identity(self):
        raw = self.study_utf8.encode('utf-8')
        if len(raw) > 512*1024 or sha256(raw).hexdigest() != self.study_sha256:
            raise ValueError('COREWEAVE origin bytes do not match their retained identity.')
        return self


Digest = Annotated[str, Field(pattern='^[0-9a-f]{64}$')]
StableID = Annotated[str, Field(pattern='^[0-9a-f]{32}$')]
Axis = tuple[FiniteFloat, FiniteFloat, FiniteFloat]


class ZoneMaterial(PlyMaterial):
    revision: str = Field(min_length=1, max_length=160)
    density_kg_m3: FiniteFloat = Field(gt=0, le=100000)


class ZonePly(LaminatePly):
    ply_id: StableID


class ZoneSection(Record):
    """Original selected section in SI, independent of the editable draft."""
    version: Literal['coreweave-zone-section-v1']
    project_sha256: Digest
    source_sha256: Digest
    geometry_revision: Digest
    schedule_revision: Digest
    provenance: dict | None
    zone_id: StableID
    label: str = Field(min_length=1, max_length=80)
    faces: list[Annotated[int, Field(strict=True, ge=1, le=8000)]] = Field(min_length=1, max_length=8000)
    area_m2: FiniteFloat = Field(gt=0)
    x: Axis
    y: Axis
    z: Axis
    materials: dict[str, ZoneMaterial] = Field(min_length=1, max_length=32)
    plies: list[ZonePly] = Field(min_length=1, max_length=MAX_PLIES)

    @model_validator(mode='after')
    def consistent(self):
        axes = np.array([self.x, self.y, self.z])
        if (np.max(abs(axes)) > 1.00000001 or
                not np.allclose(axes @ axes.T, np.eye(3), atol=3e-8, rtol=0) or np.linalg.det(axes) <= 0):
            raise ValueError('Invalid right-handed COREWEAVE frame.')
        if (self.faces != sorted(set(self.faces)) or len({p.ply_id for p in self.plies}) != len(self.plies)
                or {p.material for p in self.plies} != set(self.materials)
                or sum(p.thickness_m for p in self.plies) > 1):
            raise ValueError('Inconsistent COREWEAVE zone membership or layers.')
        return self


class ZoneSource(Record):
    kind: Literal['coreweave-zone']
    section: ZoneSection
    section_sha256: Digest

    @model_validator(mode='after')
    def verify(self):
        raw = canonical(self.section.model_dump(mode='json'))
        if len(raw) > 512*1024 or sha256(raw).hexdigest() != self.section_sha256:
            raise ValueError('COREWEAVE zone exceeds the evidence budget or its retained identity changed.')
        return self


class PatchSelection(Record):
    case: Digest
    mesh: Digest
    evidence: Digest
    field_sha256: Digest
    patch: str = Field(min_length=1, max_length=80)
    area_m2: FiniteFloat = Field(gt=0)
    sample: int = Field(ge=0, le=45000)
    element: int | None = Field(default=None, ge=1, le=5000)
    station: int | None = Field(default=None, ge=1, le=9)
    position_m: Axis | None = None
    resultants: tuple[FiniteFloat, FiniteFloat, FiniteFloat, FiniteFloat, FiniteFloat, FiniteFloat]

    @model_validator(mode='after')
    def station_binding(self):
        if any((v is not None) != bool(self.sample) for v in (self.station, self.element, self.position_m)):
            raise ValueError('Invalid patch sample reference.')
        return self


class MappedZoneSource(ZoneSource):
    kind: Literal['mapped-zone']
    mapping: PatchSelection


class LaminateRequest(Record):
    schema_version: Literal['1.0'] = '1.0'
    kind: Literal['composite_laminate_section'] = 'composite_laminate_section'
    name: str = Field(default='Laminate section', min_length=1, max_length=160)
    units: Literal['SI'] = 'SI'
    materials: dict[str, PlyMaterial] = Field(min_length=1, max_length=32)
    plies: list[LaminatePly] = Field(min_length=1, max_length=MAX_PLIES)
    membrane_n_per_m: tuple[FiniteFloat, FiniteFloat, FiniteFloat] = (0., 0., 0.)
    moment_n: tuple[FiniteFloat, FiniteFloat, FiniteFloat] = (0., 0., 0.)
    origin: LaminateSource | MappedZoneSource | ZoneSource | None = None

    @model_validator(mode='after')
    def stack(self):
        if isinstance(self.origin, ZoneSource) and not {'membrane_n_per_m', 'moment_n'} <= self.model_fields_set:
            raise ValueError('Supply all six local resultants for a COREWEAVE zone.')
        if any(not key.strip() or len(key) > 80 or not key.isprintable() for key in self.materials):
            raise ValueError('Material IDs must be printable text of 1 to 80 characters.')
        if any(ply.material not in self.materials for ply in self.plies):
            raise ValueError('Every ply must refer to an explicit material card.')
        if sum(ply.thickness_m for ply in self.plies) > 1:
            raise ValueError('Laminate section thickness exceeds 1 m.')
        return self


def canonical(value):
    import json
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')


def request_digest(request):
    return sha256(canonical(request.model_dump(mode='json'))).hexdigest()


def ply_stiffness(material):
    """Plane-stress Q in material axes, with engineering shear strain."""
    nu21 = material.nu12*material.e2_pa/material.e1_pa
    denominator = 1-material.nu12*nu21
    return np.array([[material.e1_pa/denominator, material.nu12*material.e2_pa/denominator, 0.],
                     [material.nu12*material.e2_pa/denominator, material.e2_pa/denominator, 0.],
                     [0., 0., material.g12_pa]])


def strain_transform(angle_deg):
    """Global engineering strain -> local engineering strain; stress dual is T.T."""
    m, n = cos(radians(angle_deg)), sin(radians(angle_deg))
    return np.array([[m*m, n*n, m*n], [n*n, m*m, -m*n],
                     [-2*m*n, 2*m*n, m*m-n*n]])


def laminate_stiffness(request, *, checkpoint=lambda: None):
    request = LaminateRequest.model_validate(request.model_dump(mode='json'))
    thickness = sum(p.thickness_m for p in request.plies)
    z = np.r_[0., np.cumsum([p.thickness_m for p in request.plies])]-thickness/2
    a, b, d = (np.zeros((3, 3)) for _ in range(3))
    for ply, lo, hi in zip(request.plies, z[:-1], z[1:]):
        checkpoint()
        t = strain_transform(ply.angle_deg)
        q = t.T @ ply_stiffness(request.materials[ply.material]) @ t
        a += q*(hi-lo)
        b += q*(hi*hi-lo*lo)/2
        d += q*(hi**3-lo**3)/3
    return a, b, d, z


def analyze_laminate(request, *, checkpoint=lambda: None):
    """Solve all six resultants and verify by separate through-thickness quadrature."""
    request = LaminateRequest.model_validate(request.model_dump(mode='json'))
    a, b, d, z = laminate_stiffness(request, checkpoint=checkpoint)
    thickness = float(z[-1]-z[0])
    # Scale curvature by total thickness; condition checks must not depend on
    # the different units of the A/B/D blocks or on choosing metres vs mm.
    stiffness = np.block([[a, b/thickness], [b/thickness, d/thickness**2]])
    condition = float(np.linalg.cond(stiffness))
    if not np.isfinite(stiffness).all() or not np.isfinite(condition) or condition > 1e10:
        raise CaseError('Laminate stiffness is nonfinite or too ill-conditioned for section analysis.')
    try:
        np.linalg.cholesky(stiffness)
        load = np.r_[request.membrane_n_per_m, np.asarray(request.moment_n)/thickness]
        scaled = np.linalg.solve(stiffness, load)
    except np.linalg.LinAlgError as exc:
        raise CaseError('Laminate stiffness is not positive definite.') from exc
    epsilon, curvature = scaled[:3], scaled[3:]/thickness
    rows, resultant, energy = [], np.zeros(6), 0.
    for index, (ply, lo, hi) in enumerate(zip(request.plies, z[:-1], z[1:]), 1):
        checkpoint()
        material = request.materials[ply.material]
        t, q = strain_transform(ply.angle_deg), ply_stiffness(material)
        faces = []
        for location, height in [('negative_z', lo), ('positive_z', hi)]:
            global_strain = epsilon+height*curvature
            local_strain = t @ global_strain
            local_stress = q @ local_strain
            faces.append(dict(face=location, z_m=float(height),
                strain_xy=global_strain.tolist(), strain_12=local_strain.tolist(),
                stress_xy_pa=(t.T @ local_stress).tolist(), stress_12_pa=local_stress.tolist()))
        rows.append(dict(ply=index, material=ply.material, angle_deg=ply.angle_deg,
                         thickness_m=ply.thickness_m, faces=faces))
        # Two Gauss points independently integrate linear stress and quadratic
        # energy. No multiplication by the assembled ABD enters these checks.
        for coordinate in (-1/np.sqrt(3), 1/np.sqrt(3)):
            height, weight = (lo+hi)/2+(hi-lo)*coordinate/2, (hi-lo)/2
            local_strain = t @ (epsilon+height*curvature)
            local_stress = q @ local_strain
            global_stress = t.T @ local_stress
            resultant[:3] += weight*global_stress
            resultant[3:] += weight*height*global_stress
            energy += weight*float(local_strain @ local_stress)/2
    energy = float(energy)
    work = float(load @ scaled)/2
    integrated_scaled = np.r_[resultant[:3], resultant[3:]/thickness]
    scale = max(float(np.linalg.norm(load)), 1e-300)
    checks = dict(resultant_relative=float(np.linalg.norm(integrated_scaled-load))/scale,
                  energy_work_relative=abs(energy-work)/max(abs(energy), abs(work), 1e-300))
    if (not np.isfinite(scaled).all() or not np.isfinite(energy)
            or any(not np.isfinite(v) or v > CHECK_TOLERANCE for v in checks.values())):
        raise CaseError('Laminate section failed independent resultant/energy checks.')
    density_known = all(request.materials[p.material].density_kg_m3 is not None for p in request.plies)
    mass = sum(request.materials[p.material].density_kg_m3*p.thickness_m for p in request.plies) if density_known else None
    checkpoint()
    return dict(schema_version='1.0', kind='composite_laminate_result', units='SI',
        request_sha256=request_digest(request), scope=SCOPE, conventions=CONVENTIONS,
        thickness_m=thickness, areal_mass_kg_m2=mass, a_n_per_m=a.tolist(), b_n=b.tolist(), d_n_m=d.tolist(),
        midplane_strain=epsilon.tolist(), curvature_per_m=curvature.tolist(),
        recovered_membrane_n_per_m=resultant[:3].tolist(), recovered_moment_n=resultant[3:].tolist(),
        strain_energy_j_per_m2=energy, external_work_half_j_per_m2=work,
        scaled_condition_number=condition, checks=checks, tolerance_relative=CHECK_TOLERANCE,
        passed=True, plies=rows)


def from_coreweave_candidate(raw, zone_id, load_case_id):
    """Import an explicitly selected flat-study candidate, retaining its origin.

    Saved geometry schedules use the separate frame-aware zone importer.
    """
    from .beam_archives import _json
    if len(raw) > 512*1024:
        raise CaseError('COREWEAVE flat study exceeds 512 KiB.')
    try:
        from oxcart_coreweave.model import analyze
    except ImportError as exc:
        raise CaseError('COREWEAVE is required to import a checked flat-study candidate.') from exc
    report = analyze(raw)
    data = _json(raw.removeprefix(b'\xef\xbb\xbf'), 'COREWEAVE study')
    zone = next((z for z in report['zones'] if z['zone_id'] == zone_id), None)
    if zone is None: raise CaseError('Choose an existing COREWEAVE zone.')
    load = next((c for c in zone['load_cases'] if c['id'] == load_case_id), None)
    if load is None: raise CaseError('Choose an existing COREWEAVE load case.')
    card = data['material']
    material = PlyMaterial(name=card['id'], source=card['source'],
        e1_pa=card['e1_gpa']*1e9, e2_pa=card['e2_gpa']*1e9,
        g12_pa=card['g12_gpa']*1e9, nu12=card['nu12'])
    request = LaminateRequest(name=f"{data['panel_id']}: {zone_id}"[:160], materials={'ply': material},
        plies=[LaminatePly(material='ply', thickness_m=card['ply_thickness_mm']*.001, angle_deg=angle)
               for angle in zone['candidate_angles_deg_negative_to_positive_z']],
        membrane_n_per_m=load['resultant_n_per_m'],
        origin=LaminateSource(study_utf8=raw.decode('utf-8'), study_sha256=sha256(raw).hexdigest(),
                              zone_id=zone_id, load_case_id=load_case_id))
    matrices = laminate_stiffness(request)[:3]
    for matrix, key in zip(matrices, ('a_n_per_m', 'b_n', 'd_n_m')):
        expected = np.asarray(zone[key])
        atol = max(float(np.abs(expected).max()), 1)*1e-12
        if key == 'b_n' and request.plies == request.plies[::-1]:
            # Symmetric stacks have zero coupling. The two integrations form
            # ply boundaries differently, so roundoff scales with A*h (N),
            # not the residual B. Bound both results independently.
            h = sum(ply.thickness_m for ply in request.plies)
            scale = float(np.abs(matrices[0]).max()) * h
            atol = max(1e-12, 4 * np.finfo(float).eps * len(request.plies) * scale)
            if not (np.all(np.abs(matrix) <= atol) and np.all(np.abs(expected) <= atol)):
                raise CaseError('COREWEAVE symmetric candidate has nonzero coupling.')
        elif not np.allclose(matrix, expected, rtol=1e-10, atol=atol):
            raise CaseError(f'COREWEAVE candidate stiffness mismatch in {key}.')
    return request


def example_laminate():
    material = PlyMaterial(name='Demonstration orthotropic ply', source='Illustrative constants; not a qualified material card',
        e1_pa=135e9, e2_pa=10e9, g12_pa=5e9, nu12=.3, density_kg_m3=1600)
    return LaminateRequest(name='Symmetric balanced section', materials={'carbon_demo': material},
        plies=[LaminatePly(material='carbon_demo', thickness_m=.000125, angle_deg=a)
               for a in (0, 45, -45, 90, 90, -45, 45, 0)], membrane_n_per_m=(10000., 0., 0.))


if __name__ == '__main__':
    import argparse
    from pathlib import Path
    from .composite_laminate_archives import read_laminate_request, save_laminate_run
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('request', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    arguments = parser.parse_args()
    print(save_laminate_run(read_laminate_request(arguments.request), arguments.output))
