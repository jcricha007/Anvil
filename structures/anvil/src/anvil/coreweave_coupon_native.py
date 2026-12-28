"""Checked CalculiX return. Every row is one actual integration point."""
from pathlib import Path

import numpy as np

from .beam_archives import _bytes, _json
from .composite_laminates import canonical
from .coreweave_coupon import Setup, preflight
from .coreweave_review import digest
from .layered_composite_native import solve_layered_composite, read_layered_composite_run


def bound_case(raw, zone, setup):
    case, section = preflight(raw, zone, setup)
    binding = dict(version=1, zone=zone, setup=setup.model_dump(mode='json'),
                   project=section.project_sha256)
    # Preserve the existing archive schema and include the binding in the checked request.
    case.name = 'Coreweave ' + digest(binding)
    return case, section, binding


def solve(raw, zone, setup, root, executable=None):
    case, _, binding = bound_case(raw, zone, setup)
    folder = solve_layered_composite(case, root, executable=executable)
    with (folder/'panel.cwgeom').open('xb') as stream:
        stream.write(raw)
    with (folder/'coupon.json').open('xb') as stream:
        stream.write(canonical(binding))
    return folder


def coupon_review(directory, case_id=None, assessment=None):
    folder = Path(directory)
    run = read_layered_composite_run(folder)
    result = run['result']
    saved = _json(_bytes(folder/'coupon.json', 32768), 'coupon binding')
    setup = Setup.model_validate(saved['setup'])
    case, section, binding = bound_case(_bytes(folder/'panel.cwgeom', 64*1024**2), saved['zone'], setup)
    if binding != saved or run['case'] != case:
        raise ValueError('The saved coupon does not reproduce the checked case.')
    revision = digest(binding)
    field = np.asarray(result['ip_stress_local_pa']).reshape(-1,6)
    scores = np.max(abs(field), axis=1)
    if assessment:
        from .strength_models import stress_demands
        from .strength_sources import source_from_checked
        request = assessment['request']
        if assessment['source'].evidence_sha256 != source_from_checked('layered_composite', run).evidence_sha256:
            raise ValueError('Different coupon evidence.')
        demands = stress_demands(field*request.load_factor, 'orthotropic_3d')
    rows = []
    for i, ply in enumerate(section.plies):
        elements = np.flatnonzero(np.asarray(result['element_ply']) == i)
        start, stop = int(elements[0])*27, int(elements[-1]+1)*27
        if assessment:
            limits = request.cards[ply.material].values_pa
            scores[start:stop] = np.maximum.reduce([v[start:stop]/limits[k] for k,v in demands.items()])
        point = start + int(scores[start:stop].argmax())
        e, q = divmod(point,27)
        rows.append(dict(index=i+1, ply_id=ply.ply_id, element=e+1, ip=q+1, point=point,
                         face=f'E{e+1}/IP{q+1}', angle_deg=ply.angle_deg, stress_pa=field[point].tolist()))
    return dict(format='anvil-zone-review-v1', kind='coupon', zone=section.label,
        zone_id=section.zone_id, geometry=section.geometry_revision, schedule=section.schedule_revision,
        project=section.project_sha256, axes=[section.x,section.y,section.z], request=result['request_sha256'],
        evidence=digest(run['report']), variant=False, name=('Representative' if setup.representative else 'Direct')
        + ' solid coupon', setup=binding['setup'], case_id=case_id or 'coupon-'+revision[:20],
        load_revision=revision, checks=result['checks'], rows=rows, assessment=None)
