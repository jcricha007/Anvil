"""Evaluate coherent section vectors and publish a compact element map."""
import argparse
import json
from pathlib import Path
import numpy as np

from .composite_laminate_documents import request_from_document
from .composite_laminates import analyze_laminate, canonical
from .coreweave_field import recover
from .coreweave_review import digest
from .strength_models import AllowablesCard, stress_demands


def section_request(draft, loads):
    return request_from_document(dict(draft,loads=list(map(str,loads))))


def screen(field, cards=None, factor=1., *, observe=None):
    """Cards keyed by exact elastic material hash. No default allowables."""
    if type(factor) not in (float,int) or not 0 < factor <= 1e6:
        raise ValueError('Invalid load factor.')
    cards = {k:AllowablesCard.model_validate(v) for k,v in (cards or {}).items()}
    if (len({c.environment.model_dump_json() for c in cards.values()}) > 1 or
            any(k!=c.material_sha256 or c.kind!='orthotropic_plane_stress' for k,c in cards.items())):
        raise ValueError('Incompatible environment or material.')
    drafts = field['drafts']
    sections = {k:v['origin']['section'] for k,v in drafts.items()}
    elastic = {}
    for zone,draft in drafts.items():
        req = section_request(draft, [0]*6)
        elastic[zone] = {k:digest(v.model_dump(mode='json')) for k,v in req.materials.items()}
    required = {v for group in elastic.values() for v in group.values()}
    if cards and set(cards)!=required:
        raise ValueError('Supply cards for the exact elastic revisions of all zones.')
    rows = {}
    for station in field['rows']:
        zone = station['zone']
        req = section_request(drafts[zone],station['loads'])
        result = analyze_laminate(req)
        winner = None
        for ply in result['plies']:
            i = ply['ply']
            key = elastic[zone][ply['material']]
            card = cards.get(key)
            for face in ply['faces']:
                x,y,s = face['stress_12_pa']
                if card:
                    demands = stress_demands(np.array([[x,y,0,s,0,0]])*factor,card.kind)
                    mode = max(sorted(demands),key=lambda k:demands[k][0]/card.values_pa[k])
                    limit, demand = card.values_pa[mode],float(demands[mode][0])
                    use = demand/limit
                    if not np.isfinite(use):
                        raise ValueError('Nonfinite utilization.')
                    detail = dict(criterion=mode, demand_pa=demand, allowable_pa=limit,
                                  utilization=use, margin=1/use-1 if use else None,
                                  reserve=1/use if use else None, qualification=card.qualification,
                                  allowable_revision=card.revision, source=card.source)
                else:
                    detail = dict(criterion='unassessed',utilization=None)
                if observe is not None:
                    observe(station, sections[zone]['plies'][i-1]['ply_id'], i, face, card, detail)
                score = detail['utilization'] if card else max(abs(x),abs(y),abs(s))
                if winner is None or score > winner['score']:
                    winner = dict(station, **detail, score=score, index=i, face=face['face'],
                                  ply_id=sections[zone]['plies'][i-1]['ply_id'], material=key,
                                  revision=digest(field['source']), stress_pa=[x,y,s])
        eid = str(station['element'])
        if eid not in rows or winner['score'] > rows[eid]['score']:
            rows[eid] = winner
    if set(rows) != set(map(str,field['elements'])):
        raise ValueError('Incomplete element results.')
    policy = dict(factor=factor,cards={k:c.model_dump(mode='json') for k,c in cards.items()})
    return dict(scope=field['kind'],policy=policy, materials=elastic,
                schedules={s['zone_id']:s['schedule_revision'] for s in sections.values()},
                geometry=next(iter(sections.values()))['geometry_revision'],
                mesh=field['source']['mesh'], corners_m=field['corners_m'], elements=field['elements'],
                rows=rows, cases={field['case']:field['source']})


def envelope(maps):
    first = maps[0]
    result = dict(first,rows={},cases={})
    for item in maps:
        if any(item[k]!=first[k] for k in first if k not in ('rows','cases')) or (
                set(item['cases']) & set(result['cases'])):
            raise ValueError('Duplicate case or incompatible mesh, stack or assessment policy.')
        result['cases'].update(item['cases'])
        for key,row in item['rows'].items():
            if key not in result['rows'] or (-row['score'],row['case']) < (
                    -result['rows'][key]['score'],result['rows'][key]['case']):
                result['rows'][key] = row
    return result


def publish(report,path):
    payload = canonical(dict(format='coreweave-map-1',report=report,sha256=digest(report)))
    if len(payload)>16*1024**2:
        raise ValueError('Split the map into smaller studies.')
    with Path(path).open('xb') as f:
        f.write(payload)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('project',type=Path)
    p.add_argument('setup',type=Path)
    p.add_argument('output',type=Path)
    a = p.parse_args()
    raw,setup = a.project.read_bytes(),json.loads(a.setup.read_bytes())
    maps = [screen(recover(raw,setup['zones'],row['run'],row['patch'],row['case']),
                   setup.get('cards'),setup['factor']) for row in setup['cases']]
    publish(envelope(maps),a.output)


if __name__ == '__main__':
    main()
