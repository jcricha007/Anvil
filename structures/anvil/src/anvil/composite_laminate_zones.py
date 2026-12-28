"""Explicit one-zone handoff. Only importing a project needs Coreweave."""
from hashlib import sha256

from .composite_laminates import ZoneSection, ZoneSource, canonical
from .composite_laminate_documents import LaminateDocument
from .models import CaseError


def _read(raw):
    try:
        from oxcart_coreweave.geometry_project import decode_project
        from oxcart_coreweave import fiber_frame  # Require the frame-aware reader.
    except ImportError as exc:
        raise CaseError('Install a frame-aware Coreweave package in the ANVIL runtime.') from exc
    return decode_project(raw)


def scheduled_zones(raw):
    names = sorted(_read(raw).layups)
    if not names:
        raise CaseError('The selected project has no scheduled zones.')
    return names


def zone_draft(raw, label):
    """Capture source evidence once, leaving every load unassigned."""
    project = _read(raw)
    if label not in project.layups:
        raise CaseError('Select a scheduled COREWEAVE zone.')
    schedule = project.layups[label]
    if schedule['core'] is not None:
        raise CaseError('A sandwich core requires a separate model. No core was dropped.')
    if label not in project.frames:
        raise CaseError('Define and save a planar fiber frame in COREWEAVE first.')
    from oxcart_coreweave.zone_layup import surface_area_mm2
    faces = sorted(i for i, zone in project.zones.items() if zone == label)
    identity = project.identities[label]
    keys, cards, plies = {}, {}, []
    for i, (ply_id, ply) in enumerate(zip(identity['plies'], schedule['plies'], strict=True), 1):
        card = ply['material']
        if 'e1_pa' not in card:
            raise CaseError(f'Ply {i} needs a structural material. Density alone is insufficient.')
        reference = (card['id'], card['revision'])
        key = keys.setdefault(reference, f'm{len(keys)+1}')
        cards[key] = dict(name=card['id'], revision=card['revision'], source=card['source'],
                          density_kg_m3=card['density_kg_m3'], e1_pa=card['e1_pa'], e2_pa=card['e2_pa'],
                          g12_pa=card['g12_pa'], nu12=card['nu12'])
        plies.append(dict(ply_id=ply_id, material=key, angle_deg=ply['angle_deg'],
                          thickness_m=ply['thickness_mm'] * .001))
    section = ZoneSection(version='coreweave-zone-section-v1', project_sha256=sha256(raw).hexdigest(),
        source_sha256=project.preview.sha256, geometry_revision=project.geometry_revision,
        schedule_revision=project.schedule_revision(label), provenance=project.provenance,
        zone_id=identity['zone'], label=label, faces=faces, area_m2=surface_area_mm2(project.preview, faces)*1e-6,
        materials=cards, plies=plies, **project.frames[label])
    origin = ZoneSource(kind='coreweave-zone', section=section,
                        section_sha256=sha256(canonical(section.model_dump(mode='json'))).hexdigest())
    return source_draft(origin)


def source_draft(origin):
    """Rebuild the original editor values, including the same unit conversions."""
    section = origin.section
    label = section.label
    rows = [(key, m.name, str(m.e1_pa/1e9), str(m.e2_pa/1e9), str(m.g12_pa/1e9), str(m.nu12),
             str(m.density_kg_m3), f'{m.source} | revision {m.revision}') for key, m in section.materials.items()]
    return LaminateDocument(name=label, material_rows=rows, origin=origin, loads=('',)*6,
        ply_rows=[(p.material, str(p.angle_deg), str(p.thickness_m*1000))
                  for p in section.plies]).model_dump(mode='json')
