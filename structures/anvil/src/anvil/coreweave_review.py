"""Replay a section in the owning runtime. Only return checked numerical data."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile, BadZipFile

from .composite_laminates import ZoneSource, canonical
from .composite_laminate_archives import read_laminate_run
from .composite_laminate_documents import request_from_document
from .composite_laminate_zones import source_draft

LIMIT = 8*1024*1024
MEMBERS = ('run.json', 'result.json', 'request.json')


def digest(value):
    return sha256(canonical(value)).hexdigest()


def section_review(directory, case_id=None):
    run = read_laminate_run(directory)
    request, result = run['request'], run['result']
    origin = request.origin
    if not isinstance(origin, ZoneSource):
        raise ValueError('Select a saved analysis imported from a Coreweave zone.')
    section = origin.section
    draft = source_draft(origin)
    draft['loads'] = ['0']*6
    original = request_from_document(draft)
    same = request.plies == original.plies and request.materials == original.materials
    loads = [*request.membrane_n_per_m, *request.moment_n]
    if case_id is None:
        case_id = 'manual-' + digest([section.zone_id, loads])[:24]
    if not isinstance(case_id, str) or not case_id.strip() or len(case_id) > 120 or not case_id.isprintable():
        raise ValueError('Supply a printable load case ID.')
    mapping = getattr(origin, 'mapping', None)
    mapping = mapping.model_dump(mode='json') if mapping else None
    signature = [case_id, loads, section.x, section.y, section.z]
    revision = digest(signature + ([mapping] if mapping else []))
    rows = []
    for i, ply in enumerate(result['plies']):
        for face in ply['faces']:
            rows.append(dict(index=i+1, ply_id=section.plies[i].ply_id if same else None,
                             angle_deg=ply['angle_deg'], face=face['face'], z_m=face['z_m'],
                             stress_pa=face['stress_12_pa'], strain=face['strain_12']))
    return dict(format='anvil-zone-review-v1', kind='section', zone=section.label,
                zone_id=section.zone_id, geometry=section.geometry_revision,
                schedule=section.schedule_revision, project=section.project_sha256,
                section=origin.section_sha256, axes=[section.x, section.y, section.z],
                request=result['request_sha256'], evidence=digest(run['report']),
                variant=not same, name=request.name, case_id=case_id, load_revision=revision,
                mapping=mapping, loads_edited=bool(mapping and mapping['resultants'] != loads),
                loads=loads, checks=result['checks'], rows=rows, assessment=None)


def publish(directory, destination, case_id=None):
    """Capture exact run files and verify the captured copy before exclusive creation."""
    from io import BytesIO
    from .beam_archives import _bytes
    data = BytesIO()
    with ZipFile(data, 'w') as out:
        for name in MEMBERS:
            out.writestr(name, _bytes(Path(directory)/name, 4*1024*1024))
        out.writestr('case.json', canonical(case_id))
    raw = data.getvalue()
    receipt = replay_packet(raw)
    with Path(destination).open('xb') as file:
        file.write(raw)
    return receipt


def replay_packet(raw):
    from io import BytesIO
    if len(raw) > LIMIT:
        raise ValueError('Oversized review packet.')
    try:
        with ZipFile(BytesIO(raw)) as packet, TemporaryDirectory() as tmp:
            if sorted(packet.namelist()) != sorted((*MEMBERS, 'case.json')):
                raise ValueError('Unexpected review inventory.')
            if any(i.compress_type or i.file_size > 4*1024*1024 for i in packet.infolist()):
                raise ValueError('Expected bounded uncompressed files.')
            for name in MEMBERS:
                (Path(tmp)/name).write_bytes(packet.read(name))
            case_id = json.loads(packet.read('case.json'))
            return section_review(tmp, case_id)
    except BadZipFile as exc:
        raise ValueError('Damaged review packet.') from exc


def review(path, case_id=None):
    from .beam_archives import _bytes
    path = Path(path)
    if path.is_file():
        return replay_packet(_bytes(path, LIMIT))
    if (path/'coupon.json').is_file():
        from .coreweave_coupon_native import coupon_review
        return coupon_review(path, case_id)
    if (path/'source').is_dir():
        from .coreweave_strength import strength_review
        return strength_review(path, case_id)
    return section_review(path, case_id)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', type=Path)
    parser.add_argument('--publish', type=Path)
    parser.add_argument('--case-id')
    args = parser.parse_args()
    try:
        data = (publish(args.run, args.publish, args.case_id) if args.publish
                else review(args.run, args.case_id))
        payload = canonical(data)
        if len(payload) > LIMIT:
            raise ValueError('Review exceeds 8 MiB.')
        sys.stdout.buffer.write(payload)
    except (ValueError, OSError, RuntimeError) as exc:
        parser.exit(2, str(exc)+'\n')


if __name__ == '__main__':
    main()
