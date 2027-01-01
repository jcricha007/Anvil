"""Map registered HELIX road sweeps onto a conforming C3D10 component mesh."""
import numpy as np

from .solids import shape


def road_angles(request):
    """Return one bed-plane angle per element and auditable coverage statistics.

    Use the mapped reference centre, including the six midside nodes. In
    overlapping square joins the nearest centreline wins, then export order.
    Only registration roundoff is allowed outside a sweep.
    """
    from scipy.spatial import cKDTree
    from .print_strength import axes
    part = request.part
    evidence = part.get("evidence", {})
    records = evidence.get("roads_mm")
    if (part.get("mode") != "Slicer-derived CAD" or not isinstance(records, list)
            or len(records) != evidence.get("swept_roads") or not 1 <= len(records) <= 12000):
        raise ValueError("Road axes require a sliced HELIX export with registered roads.")
    segments = np.asarray(records, float)
    if (segments.shape != (len(records), 7) or not np.isfinite(segments).all()
            or np.max(np.abs(segments)) > 1e8 or np.min(segments[:, 5:]) < .01
            or np.max(segments[:, 5:]) > 5):
        raise ValueError("Invalid printed road dimensions.")
    tetra = np.asarray(request.mesh.tetrahedra)
    nodes = np.asarray(request.mesh.nodes)
    n, _ = shape(np.full(4, .25))
    mapped = np.einsum("eni,n->ei", nodes[tetra], n)*1000
    bed = mapped @ axes(part["profile"], 0.).T
    tree = cKDTree(bed)
    distance = np.full(len(bed), np.inf)
    angle = np.full(len(bed), np.nan)
    count = np.zeros(len(bed), dtype=int)
    total = 0
    tol = 1.e-5
    for x, y, a, b, z, width, height in segments:
        length = np.hypot(a-x, b-y)
        if length < 1e-6:
            raise ValueError("Zero length printed road.")
        ux, uy = (a-x)/length, (b-y)/length
        # Split the spatial query for long thin sweeps. Final membership
        # is always tested against the full oriented rectangular sweep.
        pieces = min(128, max(1, int(np.ceil(length/(8*width)))))
        centers = np.arange(.5, pieces)/pieces
        points = np.column_stack((x+(a-x)*centers, y+(b-y)*centers, np.full(pieces, z)))
        radius = .5*np.linalg.norm([length/pieces+width, width, height])+2*tol
        hits = tree.query_ball_point(points, radius)
        total += sum(map(len, hits))
        if total > 20000000:
            raise ValueError("Road assignment exceeds work budget. Split the component.")
        ids = np.unique(np.fromiter((i for group in hits for i in group), dtype=int))
        dx, dy, dz = (bed[ids]-[x, y, z]).T
        along, cross = ux*dx+uy*dy, ux*dy-uy*dx
        end = np.maximum(0., np.maximum(-along, along-length))
        inside = ((np.maximum(end, np.abs(cross)) <= width/2+tol)
                  & (np.abs(dz) <= height/2+tol))
        count[ids[inside]] += 1
        sq = cross**2 + end**2 + dz**2
        use = inside & (sq < distance[ids]-1.e-14)
        distance[ids[use]] = sq[use]
        angle[ids[use]] = np.degrees(np.arctan2(uy, ux))
    missed = int(np.isnan(angle).sum())
    if missed:
        raise ValueError(f"{missed} element centres lie outside registered roads. Inspect placement and refine.")
    quantized = np.rint(angle) % 180
    return quantized, dict(elements=len(tetra), overlapping_centres=int((count > 1).sum()),
                           orientation_groups=len(np.unique(quantized)), bin_degrees=1,
                           max_centreline_distance_mm=float(np.sqrt(distance.max())))
