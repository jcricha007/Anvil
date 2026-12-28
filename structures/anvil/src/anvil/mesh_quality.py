"""Geometric diagnostics on the C3D10 mesh actually used by the solver."""

import csv
from pathlib import Path
import numpy as np
from .io import case_digest
from .models import CaseError
from .solids import EDGES, GAUSS, SolidMesh, shape


FIELDS = {
    "corner_mean_ratio": "Corner tetrahedron mean ratio",
    "min_sampled_normalized_jacobian": "Minimum sampled normalized Jacobian",
    "max_corner_edge_m": "Longest corner edge [m]",
    "volume_m3": "Quadrature volume [m³]",
}


def mesh_quality(mesh: SolidMesh):
    points = np.asarray(mesh.nodes)[np.asarray(mesh.tetrahedra)]
    corners = points[:, :4]
    chords = np.stack([corners[:, i] - corners[:, j] for i, j in EDGES], axis=1)
    squared = np.sum(chords**2, axis=2)
    corner_det = np.linalg.det(corners[:, 1:] - corners[:, :1])
    mean_ratio = 12 * (np.abs(corner_det) / 2) ** (2 / 3) / squared.sum(axis=1)
    minimum = np.full(len(points), np.inf)
    volume = np.zeros(len(points))
    eye = np.eye(4)
    samples = [
        *GAUSS,
        *eye,
        np.full(4, 0.25),
        *((eye[i] + eye[j]) / 2 for i, j in EDGES),
    ]
    for index, barycentric in enumerate(samples):
        _, derivative = shape(barycentric)
        matrix = np.einsum("eni,nj->eij", points, derivative)
        det = np.linalg.det(matrix)
        normalized = det / np.prod(np.linalg.norm(matrix, axis=1), axis=1)
        minimum = np.minimum(minimum, normalized)
        if index < len(GAUSS):
            volume += det / 24
    fields = dict(
        corner_mean_ratio=mean_ratio,
        min_sampled_normalized_jacobian=minimum,
        max_corner_edge_m=np.sqrt(squared.max(axis=1)),
        volume_m3=volume,
    )
    if (
        any(not np.all(np.isfinite(v)) for v in fields.values())
        or minimum.min() <= 0
        or volume.min() <= 0
    ):
        raise CaseError("Invalid Jacobian or nonfinite mesh quality.")
    return dict(
        kind="c3d10_mesh_quality",
        mesh_sha256=case_digest(mesh),
        elements=len(points),
        nodes=len(mesh.nodes),
        volume_m3=float(volume.sum()),
        fields={k: v.tolist() for k, v in fields.items()},
        statistics={
            k: dict(
                minimum=float(v.min()),
                median=float(np.median(v)),
                maximum=float(v.max()),
            )
            for k, v in fields.items()
        },
    )


def export_quality_csv(quality, file):
    path = Path(file)
    if path.suffix.lower() != ".csv":
        raise CaseError("Choose a new .csv file.")
    with path.open("x", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["mesh_sha256", "element_zero_based", *FIELDS])
        for i in range(quality["elements"]):
            writer.writerow(
                [
                    quality["mesh_sha256"],
                    i,
                    *(quality["fields"][key][i] for key in FIELDS),
                ]
            )
    return path
