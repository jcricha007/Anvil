"""C3D10 interpolation and mass-weighted mode/eigenspace matching.

No frequency or eigenvector is solved here. The fine native M_ff defines the
common metric; a whole repeated-mode cluster is matched as one subspace.
"""

import numpy as np
from .models import CaseError
from .solids import EDGES, shape
from .modal_participation import modal_matrix, matrix_columns


def interpolate_modes(mesh, vectors, points, *, cancel_event=None):
    """Evaluate straight-sided quadratic tetrahedra; never nearest-node copy."""
    try:
        from scipy.spatial import cKDTree
    except ImportError as exc:
        raise CaseError(
            "Modal tracking requires SciPy; install ANVIL with the modal or workbench3d extra."
        ) from exc

    x, t = np.asarray(mesh.nodes), np.asarray(mesh.tetrahedra)
    nodes = x[t]
    scale = float(np.ptp(x, axis=0).max())
    mid = np.array([(nodes[:, i] + nodes[:, j]) / 2 for i, j in EDGES]).transpose(
        1, 0, 2
    )
    if np.max(np.abs(nodes[:, 4:] - mid)) > 1e-10 * scale:
        raise CaseError(
            "Modal tracking currently requires straight-sided C3D10 elements."
        )
    corners = nodes[:, :4]
    centers = corners.mean(axis=1)
    radius = np.linalg.norm(corners - centers[:, None], axis=2).max()
    tree = cKDTree(centers)
    inverse = np.linalg.inv((corners[:, 1:] - corners[:, :1]).transpose(0, 2, 1))
    lower, upper = corners.min(axis=1), corners.max(axis=1)
    points, vectors = np.asarray(points, float), np.asarray(vectors, float)
    if (
        vectors.ndim != 3
        or vectors.shape[:2] != (len(x), 3)
        or not np.isfinite(vectors).all()
    ):
        raise CaseError("Invalid modal interpolation vectors.")
    if points.ndim != 2 or points.shape[1] != 3 or not np.isfinite(points).all():
        raise CaseError("Invalid modal interpolation locations.")
    output = np.empty((len(points), 3, vectors.shape[2]))
    for start in range(0, len(points), 128):
        if cancel_event is not None and cancel_event.is_set():
            raise CaseError("Modal study cancelled during shape interpolation.")
        batch = points[start : start + 128]
        candidates = tree.query_ball_point(batch, radius + scale * 1e-9)
        for local, (point, ids) in enumerate(zip(batch, candidates)):
            ids = np.array(sorted(ids), dtype=int)
            ids = ids[
                np.all(
                    (point >= lower[ids] - scale * 1e-9)
                    & (point <= upper[ids] + scale * 1e-9),
                    axis=1,
                )
            ]
            xyz = np.einsum("eij,ej->ei", inverse[ids], point - corners[ids, 0])
            bary = np.column_stack((1 - xyz.sum(axis=1), xyz))
            inside = np.flatnonzero(
                np.all((bary >= -1e-9) & (bary <= 1 + 1e-9), axis=1)
            )
            if not len(inside):
                raise CaseError(
                    "Fine-mesh point is outside the coarse mesh; extrapolation is forbidden."
                )
            chosen = inside[0]
            weights = shape(bary[chosen])[0]
            output[start + local] = np.einsum(
                "n,ncm->cm", weights, vectors[t[ids[chosen]]]
            )
    return output


def frequency_clusters(frequencies, relative_gap):
    f = np.asarray(frequencies, float)
    if (
        f.ndim != 1
        or not len(f)
        or not np.isfinite(f).all()
        or np.any(f <= 0)
        or np.any(np.diff(f) < 0)
    ):
        raise CaseError("Cluster frequencies must be finite, positive and ordered.")
    groups = [[0]]
    for i in range(1, len(f)):
        if (f[i] - f[i - 1]) / f[i] <= relative_gap:
            groups[-1].append(i)
        else:
            groups.append([i])
    return groups


def _basis(vectors, matrix):
    v = np.asarray(vectors, float)
    gram = v.T @ matrix_columns(matrix, v)
    if not np.isfinite(gram).all() or np.any(np.diag(gram) <= 0):
        raise CaseError("Invalid mass-weighted subspace.")
    v = v / np.sqrt(np.diag(gram))
    gram = v.T @ matrix_columns(matrix, v)
    values, axes = np.linalg.eigh((gram + gram.T) / 2)
    if values.min() <= 1e-10 * values.max():
        raise CaseError("Linearly dependent modal tracking subspace.")
    return v @ (axes / np.sqrt(values))


def subspace_correlation(left, right, matrix):
    if left.shape[1] != right.shape[1]:
        raise CaseError("Subspace dimensions differ.")
    a, b = _basis(left, matrix), _basis(right, matrix)
    singular = np.linalg.svd(a.T @ matrix_columns(matrix, b), compute_uv=False)
    if not np.isfinite(singular).all() or singular.max() > 1 + 1e-8:
        raise CaseError("Invalid principal-angle metric.")
    squared = np.clip(singular, 0, 1) ** 2
    return dict(
        minimum_correlation=float(squared.min()), mean_correlation=float(squared.mean())
    )


def assign_clusters(scores):
    """Global one-to-one maximum correlation; margin to the best alternative."""
    try:
        from scipy.optimize import linear_sum_assignment
    except ImportError as exc:
        raise CaseError(
            "Modal tracking requires SciPy; install ANVIL with the modal or workbench3d extra."
        ) from exc

    scores = np.asarray(scores, float)
    if not scores.size or scores.shape[0] > scores.shape[1]:
        return None, 0.0
    cost = np.where(scores >= 0, 1 - scores, 1e6)
    rows, cols = linear_sum_assignment(cost)
    if np.any(scores[rows, cols] < 0):
        return None, 0.0
    best = float(scores[rows, cols].sum())
    margin = 1.0
    for row, col in zip(rows, cols):
        alternative = cost.copy()
        alternative[row, col] = 1e6
        other_rows, other_cols = linear_sum_assignment(alternative)
        if np.all(alternative[other_rows, other_cols] < 1e6):
            margin = min(
                margin, max(0.0, best - float(scores[other_rows, other_cols].sum()))
            )
    return cols.tolist(), margin


def compare_modes(previous, current, previous_groups, request, *, cancel_event=None):
    old = previous["result"]["modes"]
    new = current["result"]["modes"]
    frequency = [m["frequency_hz"] for m in new]
    # The final cluster has no upper neighbour and cannot be declared complete.
    candidates = frequency_clusters(frequency, request.cluster_relative_gap)[:-1]
    matrix, indices = modal_matrix(current["request"], current["directory"])
    vectors = np.array([m["shape_unit_peak"] for m in old]).transpose(1, 2, 0)
    mapped = interpolate_modes(
        previous["case"].mesh,
        vectors,
        current["case"].mesh.nodes,
        cancel_event=cancel_event,
    ).reshape(-1, len(old))[indices]
    native = (
        np.array([m["shape_unit_peak"] for m in new]).reshape(len(new), -1).T[indices]
    )
    scores = np.full((len(previous_groups), len(candidates)), -1.0)
    for i, left in enumerate(previous_groups):
        for j, right in enumerate(candidates):
            if len(left) == len(right):
                scores[i, j] = subspace_correlation(
                    mapped[:, left], native[:, right], matrix
                )["minimum_correlation"]
    assignment, margin = assign_clusters(scores)
    if assignment is None:
        return dict(
            groups=[],
            next_groups=[],
            assignment_margin=margin,
            tracking_resolved=False,
            within_tolerance=False,
            reason="No complete one-to-one match of equal-size clusters; increase modes or resolve cluster grouping.",
        )
    rows = []
    for i, j in enumerate(assignment):
        left, right = previous_groups[i], candidates[j]
        a, b = (
            np.sort([old[k]["frequency_hz"] for k in left]),
            np.sort([frequency[k] for k in right]),
        )
        change = float(np.max(np.abs(a - b) / np.maximum(a, b)))
        pa = sum(
            np.array(previous["participation"]["modes"][k]["effective_mass_fraction"])
            for k in left
        )
        pb = sum(
            np.array(current["participation"]["modes"][k]["effective_mass_fraction"])
            for k in right
        )
        mass_change = float(np.max(np.abs(pa - pb)))
        rows.append(
            dict(
                track=i + 1,
                previous_modes=[k + 1 for k in left],
                current_modes=[k + 1 for k in right],
                kind="mode" if len(left) == 1 else "eigenspace",
                minimum_correlation=float(scores[i, j]),
                frequency_relative_change=change,
                previous_frequency_hz=a.tolist(),
                current_frequency_hz=b.tolist(),
                effective_fraction_xyz=pb.tolist(),
                effective_fraction_absolute_change=mass_change,
                within_tolerance=change <= request.frequency_tolerance_relative
                and mass_change <= request.mass_fraction_tolerance_absolute,
            )
        )
    resolved = margin >= request.assignment_margin_minimum and all(
        row["minimum_correlation"] >= request.minimum_correlation for row in rows
    )
    return dict(
        groups=rows,
        next_groups=[candidates[j] for j in assignment],
        assignment_margin=margin,
        tracking_resolved=resolved,
        within_tolerance=resolved and all(r["within_tolerance"] for r in rows),
        reason="Matched with the fine native mass metric."
        if resolved
        else "Weak or ambiguous shape matching; no convergence claim.",
    )
