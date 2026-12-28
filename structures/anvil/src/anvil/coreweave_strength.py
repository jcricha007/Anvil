"""Return the controlling maximum-stress mode at every checked ply face."""
from math import isclose
from pathlib import Path

from .strength_archives import read_strength_run
from .strength_models import stress_demands
from .coreweave_review import section_review, digest


def strength_review(directory, case_id=None):
    run = read_strength_run(directory)
    request, source = run['request'], run['source']
    root = Path(directory)/'source'
    if source.kind == 'layered_composite':
        from .coreweave_coupon_native import coupon_review
        record = coupon_review(root, case_id, run)
        kind = 'orthotropic_3d'
    elif source.kind == 'laminate_section':
        record = section_review(root, case_id)
        kind = 'orthotropic_plane_stress'
    else:
        raise ValueError('Select a zone laminate or coupon strength run.')
    if record['request'] != source.case_sha256:
        raise ValueError('Section changed during assessment review.')
    rows = record['rows']
    demands = stress_demands(source.stress*request.load_factor, kind)
    for i, row in enumerate(rows):
        i = row.get('point', i)
        key = source.material_ids[i]
        card = request.cards[key]
        ratios = {mode: float(v[i])/card.values_pa[mode] for mode, v in demands.items()}
        mode = max(sorted(ratios), key=ratios.get)
        utilization = ratios[mode]
        reserve = 1/utilization if utilization else None
        row.update(material=key, criterion=mode if utilization else 'zero demand',
                   demand_pa=float(demands[mode][i]), allowable_pa=card.values_pa[mode] if utilization else None,
                   utilization=utilization, reserve=reserve, margin=reserve-1 if utilization else None,
                   qualification=card.qualification, revision=card.revision, allowable_source=card.source)
    peak = max(r['utilization'] for r in rows)
    if not isclose(peak, run['result']['governing']['utilization'], rel_tol=1e-12):
        raise ValueError('Ply envelope disagrees with replayed assessment.')
    record['assessment'] = dict(id=run['result']['request_sha256'], factor=request.load_factor,
        environment=run['result']['environment'], status=run['result']['status'],
        basis=digest({k: v.model_dump(mode='json') for k, v in request.cards.items()}))
    return record
