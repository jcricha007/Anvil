"""Resolve narrow periodic CAD bands without altering their source geometry."""
import math

from .models import CaseError
from .solids import MAX_SOLID_NODES


def refine_periodic_bands(gmsh, size_m):
    """Match subdivisions on adjoining closed curves and their periodic seams.

    As in WHISPER's narrow-feature sizing, two independently sampled circular
    boundaries can cross through a thin annular face despite valid CAD. Keep
    the curves and constrain their discretization together.
    """
    width_limit = min(.001, size_m/10)
    target = min(.001, size_m/10)
    groups, bands, seams = [], [], {}
    for _, surface in gmsh.model.getEntities(2):
        boundary = {abs(int(tag)) for dim, tag in gmsh.model.getBoundary([(2, surface)], oriented=False) if dim == 1}
        if len(boundary) != 2 or any(gmsh.model.getBoundary([(1, c)], oriented=False) for c in boundary):
            continue
        lengths = {c: gmsh.model.occ.getMass(1, c) for c in boundary}
        perimeter = sum(lengths.values())
        width = 2*gmsh.model.occ.getMass(2, surface)/perimeter if perimeter else float('inf')
        if width >= width_limit:
            continue
        bands.append(surface)
        signed = [int(tag) for dim, tag in gmsh.model.getBoundary([(2, surface)], combined=False, oriented=True) if dim == 1]
        for curve in {abs(tag) for tag in signed}:
            if curve in signed and -curve in signed:
                count = max(2, math.ceil(gmsh.model.occ.getMass(1, curve)/target)+1)
                if count > MAX_SOLID_NODES:
                    raise CaseError('Narrow CAD seam refinement exceeds the structural node budget.')
                gmsh.model.mesh.setTransfiniteCurve(curve, count)
                seams[str(curve)] = count
        group = dict(curves=set(boundary), lengths=lengths)
        for previous in [g for g in groups if g['curves'] & boundary]:
            group['curves'].update(previous['curves'])
            group['lengths'].update(previous['lengths'])
            groups.remove(previous)
        groups.append(group)
    fields = []
    for group in groups:
        count = max(3, math.ceil(max(group['lengths'].values())/target)+1)
        if count*len(group['curves']) > MAX_SOLID_NODES:
            raise CaseError('Narrow CAD band refinement exceeds the structural node budget.')
        for curve in group['curves']:
            gmsh.model.mesh.setTransfiniteCurve(curve, count)
        distance = gmsh.model.mesh.field.add('Distance')
        gmsh.model.mesh.field.setNumbers(distance, 'CurvesList', sorted(group['curves']))
        gmsh.model.mesh.field.setNumber(distance, 'Sampling', max(count, 100))
        threshold = gmsh.model.mesh.field.add('Threshold')
        for key, value in (('InField', distance), ('SizeMin', target), ('SizeMax', size_m),
                           ('DistMin', 2*target), ('DistMax', 2*target+2*size_m)):
            gmsh.model.mesh.field.setNumber(threshold, key, value)
        fields.append(threshold)
    if fields:
        combined = gmsh.model.mesh.field.add('Min')
        gmsh.model.mesh.field.setNumbers(combined, 'FieldsList', fields)
        gmsh.model.mesh.field.setAsBackgroundMesh(combined)
        gmsh.option.setNumber('Mesh.MeshSizeMin', min(.0001, target/10))
        gmsh.option.setNumber('Mesh.MeshSizeExtendFromBoundary', 0)
    return dict(method='matched periodic CAD bands', narrow_band_faces=bands,
                seam_node_counts=seams, width_limit_m=width_limit, target_size_m=target,
                transition_m=2*size_m)
