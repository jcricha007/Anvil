"""Through-wall resolution along a finite, near-normal probe in installed mm."""
import numpy as np


def trace(x, t, probe):
    """Clip a segment against the four barycentric half-spaces of each cell."""
    start, end = np.asarray(probe.start_mm), np.asarray(probe.end_mm)
    vector = end-start
    length = np.linalg.norm(vector)
    if not np.isfinite(length) or length < .01:
        raise ValueError("Use distinct through-wall probe endpoints in mm.")
    direction = vector/length
    corners = x[t[:, :4]]
    hit = ((corners.min(axis=1) <= np.maximum(start, end)).all(axis=1)
           & (corners.max(axis=1) >= np.minimum(start, end)).all(axis=1))
    tet = corners[hit]
    if not len(tet):
        raise ValueError("The probe misses the selected skin.")
    basis = np.linalg.inv(tet[:, 1:]-tet[:, :1])
    tail = np.einsum("ni,nij->nj", start-tet[:, 0], basis)
    intercept = np.column_stack((1-tail.sum(axis=1), tail))
    normals = np.concatenate((-basis.sum(axis=2, keepdims=True), basis), axis=2)
    slope = np.einsum("i,nij->nj", direction, normals)
    cut = np.divide(-intercept, slope, out=np.zeros_like(slope), where=abs(slope) > 1.e-12)
    entry = np.where(slope > 1.e-12, cut, -np.inf)
    exit_ = np.where(slope < -1.e-12, cut, np.inf)
    left, right = entry.max(axis=1), exit_.min(axis=1)
    parallel_out = ((abs(slope) <= 1.e-12) & (intercept < -1.e-9)).any(axis=1)
    ids = np.flatnonzero((np.minimum(right, length)-np.maximum(left, 0.) > 1.e-7) & ~parallel_out)
    if not len(ids):
        raise ValueError("The probe misses the selected skin.")
    ids = ids[np.argsort(left[ids])]
    a, b = left[ids], right[ids]
    if (a[0] <= 1.e-6 or b[-1] >= length-1.e-6 or np.any(abs(b[:-1]-a[1:]) > 1.e-6)):
        raise ValueError("Cross one continuous wall with both probe endpoints in air. Avoid coincident faces.")
    cosines = []
    for j, face in ((ids[0], entry[ids[0]].argmax()), (ids[-1], exit_[ids[-1]].argmin())):
        cosines.append(float(abs(slope[j, face])/np.linalg.norm(normals[j, :, face])))
    if min(cosines) < np.cos(np.deg2rad(25.)):
        raise ValueError("Aim within 25 degrees of the normal on both skin faces.")
    span = float(b[-1]-a[0])
    return dict(part=probe.part, start_mm=start.tolist(), end_mm=end.tolist(),
                centre_mm=(start+.5*(a[0]+b[-1])*direction).tolist(),
                wall_path_mm=span, cells=len(ids), largest_chord_mm=float(max(b-a)),
                requested_intervals=probe.intervals, min_normal_cosine=min(cosines))


def sufficient(row):
    return (row["cells"] >= row["requested_intervals"] and
            row["largest_chord_mm"]*row["requested_intervals"] <= row["wall_path_mm"]+1.e-6)


def refine(x, t, probe, rebuild, size, progress):
    first = trace(x, t, probe)
    if first["wall_path_mm"] > 1.9*probe.radius_mm:
        raise ValueError("Increase the refinement radius to cover the complete wall.")
    centre = np.array(first["centre_mm"])
    target = min(.9*size, first["wall_path_mm"]/probe.intervals)
    for _ in range(4):
        if target < .1 or probe.radius_mm > 24*target:
            raise ValueError("Through-wall size budget exceeded. Reduce radius or requested intervals.")
        progress(f"Refining {probe.part} through the skin at {target:.3g} mm")
        x, t = rebuild((centre, probe.radius_mm, target, "skin"))
        row = trace(x, t, probe)
        if sufficient(row):
            return x, t
        target *= .72
    raise ValueError("Through-wall chord limit was not met. Review the probe and local sizes.")


def verify(x, t, bodies, probe):
    matches = [b for b in bodies if b["name"] == probe.part and b["role"] == "skin"]
    if len(matches) != 1:
        raise ValueError("Choose one installed skin for local through-wall refinement.")
    body = matches[0]
    row = trace(x[body["start"]:body["end"]]*1000,
                t[body["first"]:body["stop"]]-body["start"], probe)
    if not sufficient(row) or row["wall_path_mm"] > 1.9*probe.radius_mm:
        raise ValueError("Mesh fails the reviewed through-wall probe.")
    return row
