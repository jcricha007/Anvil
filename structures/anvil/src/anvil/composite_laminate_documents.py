"""Plain bounded editor drafts for standalone ANVIL and SKYFALL snapshots."""
from pydantic import Field, model_validator
from typing import Literal

from .models import Record
from .composite_laminates import LaminateRequest, LaminateSource, ZoneSource, MappedZoneSource, canonical


class LaminateDocument(Record):
    schema_version: Literal['1.0'] = '1.0'
    kind: Literal['laminate_editor_draft'] = 'laminate_editor_draft'
    name: str = Field(max_length=160)
    # ID, display name, E1/E2/G12 GPa, nu12, density kg/m3 (blank=unknown), source.
    material_rows: list[tuple[str, str, str, str, str, str, str, str]] = Field(max_length=32)
    # Material ID, angle deg, thickness mm. Incomplete values remain text.
    ply_rows: list[tuple[str, str, str]] = Field(max_length=256)
    loads: tuple[str, str, str, str, str, str]
    origin: LaminateSource | MappedZoneSource | ZoneSource | None = None

    @model_validator(mode='after')
    def bounded_text(self):
        for row in self.material_rows:
            if any(len(value) > limit for value, limit in zip(row, (80, 160, 80, 80, 80, 80, 80, 500))):
                raise ValueError('Laminate material draft text is too long.')
        if any(len(value) > 80 for row in self.ply_rows for value in row) or any(len(value) > 80 for value in self.loads):
            raise ValueError('Laminate ply/load draft text is too long.')
        if len(canonical(self.model_dump(mode='json'))) > 1024*1024:
            raise ValueError('Laminate editor document exceeds 1 MiB.')
        return self


def validate_laminate_document(value):
    return LaminateDocument.model_validate(value).model_dump(mode='json')


def document_from_request(request):
    return LaminateDocument(name=request.name,
        material_rows=[(key, m.name, str(m.e1_pa/1e9), str(m.e2_pa/1e9), str(m.g12_pa/1e9), str(m.nu12),
                        '' if m.density_kg_m3 is None else str(m.density_kg_m3), m.source)
                       for key, m in request.materials.items()],
        ply_rows=[(p.material, str(p.angle_deg), str(p.thickness_m*1000)) for p in request.plies],
        loads=tuple(str(v) for v in (*request.membrane_n_per_m, *request.moment_n)), origin=request.origin).model_dump(mode='json')


def request_from_document(value):
    document = LaminateDocument.model_validate(value)
    if isinstance(document.origin, ZoneSource) and any(not v.strip() for v in document.loads):
        raise ValueError('Enter all six resultants in the local zone frame. Use 0 for unloaded components.')
    materials = {}
    for key, name, e1, e2, g12, nu, density, source in document.material_rows:
        if key in materials: raise ValueError('Material IDs must be unique.')
        materials[key] = dict(name=name, source=source, e1_pa=float(e1)*1e9,
            e2_pa=float(e2)*1e9, g12_pa=float(g12)*1e9, nu12=float(nu),
            density_kg_m3=None if not density.strip() else float(density))
    return LaminateRequest(name=document.name, materials=materials,
        plies=[dict(material=key, angle_deg=float(angle), thickness_m=float(thickness)*.001)
               for key, angle, thickness in document.ply_rows],
        membrane_n_per_m=tuple(float(v) for v in document.loads[:3]),
        moment_n=tuple(float(v) for v in document.loads[3:]), origin=document.origin)
