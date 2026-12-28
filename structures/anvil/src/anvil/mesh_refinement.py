"""Face-local size fields for axis-aligned boxes and portable mesh verification."""

import hashlib
from pathlib import Path
from typing import Literal
import numpy as np
from pydantic import Field, FiniteFloat, model_validator
from .beam_archives import _bytes, _json, _same
from .io import case_digest
from .models import CaseError
from .mesh_quality import mesh_quality
from .solids import SolidGeometry, SolidMesh, FACES


BOX_FACES = ("xmin", "xmax", "ymin", "ymax", "zmin", "zmax")


class RefinedBoxGeometry(SolidGeometry):
    kind: Literal["refined_box_mesh"] = "refined_box_mesh"
    shape: Literal["box"] = "box"
    region: Literal["xmin", "xmax", "ymin", "ymax", "zmin", "zmax"]
    fine_size_m: FiniteFloat = Field(ge=1e-6, le=100)
    transition_m: FiniteFloat = Field(gt=0, le=100)

    @model_validator(mode="after")
    def size_limits(self):
        fine, coarse = self.fine_size_m, self.mesh_size_m
        dims = (self.length_m, self.width_m, self.height_m)
        length = dims["xyz".index(self.region[0])]
        if not coarse / 8 <= fine < coarse:
            raise ValueError(
                "Fine size must be smaller than bulk size and at least one eighth of it."
            )
        if not fine <= self.transition_m <= length:
            raise ValueError(
                "Transition must span at least one fine size and fit along the selected axis."
            )
        area = np.prod(dims) / length
        # Integral of 1/h³ over the box for the piecewise linear size field.
        estimate = area * (
            (length - self.transition_m) / coarse**3
            + self.transition_m * (fine + coarse) / (2 * fine**2 * coarse**2)
        )
        if estimate > 3500:
            raise ValueError(
                "Refinement exceeds the mesh preparation budget. Increase fine size or reduce transition depth."
            )
        return self

    def base_geometry(self):
        return SolidGeometry.model_validate(
            self.model_dump(include=set(SolidGeometry.model_fields))
        )

    def set_background_field(self, gmsh):
        axis = self.region[0]
        end = (
            dict(x=self.length_m, y=self.width_m, z=self.height_m)[axis]
            if self.region.endswith("max")
            else 0.0
        )
        slope = (self.mesh_size_m - self.fine_size_m) / self.transition_m
        expression = f"Min({self.mesh_size_m:.17g},{self.fine_size_m:.17g}+{slope:.17g}*Abs({axis}-{end:.17g}))"
        fields = gmsh.model.mesh.field
        tag = fields.add("MathEval")
        fields.setString(tag, "F", expression)
        fields.setAsBackgroundMesh(tag)
        for option in (
            "MeshSizeExtendFromBoundary",
            "MeshSizeFromPoints",
            "MeshSizeFromCurvature",
        ):
            gmsh.option.setNumber("Mesh." + option, 0)
        gmsh.option.setNumber("Mesh.MeshSizeMin", self.fine_size_m)


def geometry_recipe(value):
    if isinstance(value, SolidGeometry):
        value = value.model_dump()
    model = (
        RefinedBoxGeometry
        if isinstance(value, dict) and value.get("kind") == "refined_box_mesh"
        else SolidGeometry
    )
    return model.model_validate(value)


def face_spacing(mesh, recipe):
    # Match ALL six-node exterior facets on each physical plane, including midsides.
    points = np.asarray(mesh.nodes)
    cells = np.asarray(mesh.tetrahedra)
    extent = (recipe.length_m, recipe.width_m, recipe.height_m)
    bounds = np.array([points.min(axis=0), points.max(axis=0)])
    tolerance = 1e-9 * max(extent)
    if not np.allclose(
        bounds, np.array([(0.0, 0.0, 0.0), extent]), atol=tolerance, rtol=0
    ):
        raise CaseError("Mesh dimensions differ from the requested box.")
    statistics = {}
    for name in BOX_FACES:
        axis = "xyz".index(name[0])
        end = extent[axis] if name.endswith("max") else 0.0
        expected = set()
        for f, local in enumerate(FACES, 1):
            mask = (
                np.max(np.abs(points[cells[:, local], axis] - end), axis=1) <= tolerance
            )
            expected.update((int(e), f) for e in np.flatnonzero(mask))
        pairs = mesh.face_regions.get(name, [])
        if not expected or set(pairs) != expected:
            raise CaseError(f"Box face assignment mismatch: {name}.")
        triangles = np.array(
            [points[cells[e, list(FACES[f - 1][:3])]] for e, f in pairs]
        )
        areas = (
            np.linalg.norm(
                np.cross(
                    triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0]
                ),
                axis=1,
            )
            / 2
        )
        expected_area = extent[(axis + 1) % 3] * extent[(axis + 2) % 3]
        if not np.isclose(areas.sum(), expected_area, rtol=1e-8, atol=0):
            raise CaseError(f"Incomplete box surface area: {name}.")
        statistics[name] = dict(
            facets=len(pairs),
            area_m2=float(areas.sum()),
            median_facet_area_m2=float(np.median(areas)),
        )
    return statistics


def refinement_evidence(mesh, request):
    if (
        not request.matches_provenance(mesh.provenance.get("refinement"))
        or not request.base_geometry().matches_provenance(mesh.provenance.get("geometry"))
        or mesh.provenance.get("gmsh_version") != "4.15.2"
    ):
        raise CaseError("Mesh provenance differs from the submitted refinement.")
    quality = mesh_quality(mesh)
    native_volume = mesh.provenance.get("mesh_volume_m3")
    cad_volume = mesh.provenance.get("cad_volume_m3")
    if mesh.provenance.get("gmsh_to_ccx_order") != [
        1,
        2,
        3,
        4,
        5,
        6,
        7,
        8,
        10,
        9,
    ] or not all(
        isinstance(v, (float, int))
        and np.isclose(v, quality["volume_m3"], rtol=1e-8, atol=0)
        for v in (native_volume, cad_volume)
    ):
        raise CaseError("Mesh volume or element ordering provenance is inconsistent.")
    if not np.isclose(
        quality["volume_m3"],
        request.length_m * request.width_m * request.height_m,
        rtol=1e-8,
        atol=0,
    ):
        raise CaseError("Mesh volume differs from the requested box.")
    return dict(
        request_sha256=case_digest(request),
        quality=quality,
        faces=face_spacing(mesh, request),
    )


def read_refined_mesh(directory, expected=None):
    root = Path(directory)
    if root.is_symlink() or not root.is_dir():
        raise CaseError("Choose a regular refined mesh directory.")
    report = _json(_bytes(root / "run.json", 128 * 1024), "refined mesh run")
    if (
        root.is_symlink()
        or report.get("kind") != "refined_box_mesh"
        or report.get("passed") is not True
        or report.get("oversize_artifacts") != []
        or "error" in report
    ):
        raise CaseError("Choose a complete refined box mesh archive.")
    from .mystran_native import MAX_WORK_BYTES

    files = report.get("files")
    required = {
        "request.json",
        "mesh.json",
        "quality.json",
        "mesh-artifact.json",
        "mesh.stdout.log",
        "mesh.stderr.log",
        "mesh-progress.json",
    }
    if not isinstance(files, dict) or files.keys() != required:
        raise CaseError("Incomplete mesh evidence.")
    actual = set()
    total = 0
    for path in root.iterdir():
        if path.is_symlink() or not path.is_file():
            raise CaseError("Invalid mesh archive payload.")
        if path.name == "run.json":
            continue
        actual.add(path.name)
        data = _bytes(path)
        total += len(data)
        if (
            total > MAX_WORK_BYTES
            or files.get(path.name) != hashlib.sha256(data).hexdigest()
        ):
            raise CaseError("Mesh artifact checksum mismatch.")
    if actual != files.keys():
        raise CaseError("Mesh inventory mismatch.")
    request = RefinedBoxGeometry.model_validate_json(_bytes(root / "request.json"))
    mesh = SolidMesh.model_validate_json(_bytes(root / "mesh.json"))
    artifact = _json(_bytes(root / "mesh-artifact.json"), "mesh artifact")
    if (
        artifact.get("kind") != "volume_mesh"
        or artifact.get("parents") != {"request": files["request.json"]}
        or artifact.get("sha256") != files["mesh.json"]
        or artifact.get("payload") != "mesh.json"
        or expected is not None
        and request != expected
    ):
        raise CaseError("Refined mesh request/artifact mismatch.")
    progress = _json(_bytes(root / "mesh-progress.json"), "mesh progress")
    if progress != dict(
        stage="completed", nodes=len(mesh.nodes), elements=len(mesh.tetrahedra)
    ):
        raise CaseError("Incomplete mesh generation progress.")
    evidence = refinement_evidence(mesh, request)
    stored = _json(_bytes(root / "quality.json"), "mesh quality")
    if (
        not _same(evidence, stored)
        or report.get("provenance") != mesh.provenance
        or report.get("nodes") != len(mesh.nodes)
        or report.get("elements") != len(mesh.tetrahedra)
    ):
        raise CaseError("Refined mesh quality or identity does not reproduce.")
    return mesh, evidence
