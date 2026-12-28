"""Map complete planar shell patches without splitting element ownership."""
import argparse
import json
from pathlib import Path

import numpy as np

from .composite_laminate_zones import zone_draft, _read
from .coreweave_mapping import coverage, _pairs, _area
from .coreweave_resultants import checked_patch
from .coreweave_review import digest
from .composite_laminates import canonical


def regions(raw, labels, corners):
    """Return verified source drafts and one owner per positively wound quad."""
    if not 1 <= len(labels) <= 32 or len(set(labels)) != len(labels):
        raise ValueError('Select unique scheduled zones.')
    project = _read(raw)
    drafts = {name: zone_draft(raw, name) for name in labels}
    first = drafts[labels[0]]['origin']['section']
    basis = np.array([first[k] for k in 'xyz'])
    origin = corners[0,0]
    triangles, names = [], []
    for name, draft in drafts.items():
        section = draft['origin']['section']
        if np.linalg.norm(basis[2]-section['z']) > 1e-8:
            raise ValueError('Inconsistent zone normals.')
        for face in project.preview.faces:
            if face.id in section['faces']:
                for tri in face.triangles:
                    triangles.append([face.points_mm[i] for i in tri])
                    names.append(name)
    t = np.asarray(triangles)*.001-origin
    q = corners-origin
    if max(abs(t @ basis[2]).max(),abs(q @ basis[2]).max()) > 1e-8:
        raise ValueError('Offset midplanes.')
    t, q = t @ basis[:2].T, q @ basis[:2].T
    if _area(t[0]) < 0:
        t = t[:,::-1]
    coverage(t,q)
    owners = [None]*len(q)
    for i,j,area in _pairs(t,q):
        if area > 1e-10*_area(q[j]):
            if owners[j] and owners[j] != names[i]:
                raise ValueError(f'Element {j+1} straddles a boundary. Remesh along zone edges.')
            owners[j] = names[i]
    if set(owners) != set(labels):
        raise ValueError('Incomplete zone ownership.')
    return drafts, owners


def map_field(raw, labels, recovered, case):
    xyz = recovered['xyz']
    corners = xyz[:,:4]
    if np.max(abs(xyz[:,4:]-(corners+np.roll(corners,-1,axis=1))/2)) > 1e-10:
        raise ValueError('Straight S8 edges required.')
    drafts, owners = regions(raw,labels,corners)
    rows = []
    for i,name in enumerate(owners):
        section = drafts[name]['origin']['section']
        axes = np.array([section[k] for k in 'xyz'])
        rot = axes @ np.asarray(recovered['axes']).T
        if not np.allclose(rot[2],[0,0,1],rtol=0,atol=1e-8):
            raise ValueError('Mismatched patch frame.')
        for j,loads in enumerate(recovered['values'][i]):
            values = []
            for x,y,xy in loads.reshape(2,3):
                tensor = rot[:2,:2] @ [[x,xy],[xy,y]] @ rot[:2,:2].T
                values.extend(tensor[[0,1,0],[0,1,1]].tolist())
            rows.append(dict(zone=name, zone_id=section['zone_id'], case=case,
                element=int(recovered['elements'][i])+1, station=j+1,
                position_m=recovered['positions'][i,j].tolist(), weight_m2=float(recovered['area_weights'][i,j]),
                axes=axes.tolist(), loads=values))
    return dict(kind='one-way isotropic', case=case, drafts=drafts, rows=rows,
                corners_m=corners.tolist(), elements=(recovered['elements']+1).tolist(),
                source={k:recovered[k] for k in ('case','mesh','evidence','patch')})


def recover(raw, labels, directory, patch, case):
    first = zone_draft(raw,labels[0])['origin']['section']
    return map_field(raw, labels, checked_patch(directory,patch,[first[k] for k in 'xyz']),case)


def save_field(field, root):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=False)
    chunks = []
    for start in range(0,len(field['rows']),288):
        rows = field['rows'][start:start+288]
        (root/f'{len(chunks)}.json').write_bytes(canonical(rows))
        chunks.append(digest(rows))
    header = {k:v for k,v in field.items() if k != 'rows'}
    header.update(chunks=chunks, version=1)
    (root/'field.json').write_bytes(canonical(header))
    return digest(header)


def read_chunk(root, expected, index):
    from .beam_archives import _bytes
    root = Path(root)
    header = json.loads(_bytes(root/'field.json',16*1024**2))
    if (digest(header) != expected or header['version'] != 1 or type(index) is not int
            or not 0 <= index < len(header['chunks'])):
        raise ValueError('Changed field or invalid chunk.')
    rows = json.loads(_bytes(root/f'{index}.json',2*1024**2))
    if len(rows)>288 or digest(rows) != header['chunks'][index]:
        raise ValueError('Damaged station field.')
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('project','run','patch','case','output'):
        parser.add_argument(key)
    parser.add_argument('zones',nargs='+')
    a = parser.parse_args()
    f = recover(Path(a.project).read_bytes(),a.zones,a.run,a.patch,a.case)
    print(save_field(f,a.output))


if __name__ == '__main__':
    main()
