"""CAD inspection/selection shared by native meshing and host applications."""

from pathlib import Path
from typing import Literal
import json, math, hashlib
from pydantic import Field, StrictInt, FiniteFloat
from .models import Record, CaseError

CAD_SUFFIXES = {
    ".step": "step",
    ".stp": "step",
    ".iges": "iges",
    ".igs": "iges",
    ".brep": "brep",
}
CAD_FILES = {"step": "source.step", "iges": "source.iges", "brep": "source.brep"}


class CadOptions(Record):
    schema_version: Literal["1.0"] = "1.0"
    body_index: StrictInt | None = Field(default=None, ge=0)
    heal: bool = False
    heal_tolerance_m: FiniteFloat = Field(default=1e-8, gt=0, le=1e-4)


def source_file(path, shape=None):
    source = Path(path or "").expanduser()
    if (
        source.is_symlink()
        or not source.is_file()
        or source.stat().st_size > 64 * 1024**2
    ):
        raise CaseError("Choose a regular CAD file up to 64 MiB.")
    kind = CAD_SUFFIXES.get(source.suffix.lower())
    if kind is None or (shape is not None and kind != shape):
        raise CaseError("CAD file type must match STEP, IGES or BREP geometry.")
    return source.resolve(), kind


def load_cad(gmsh, request, folder):
    """Import explicit source units; optional audited sewing never removes details."""
    options_path = folder / "cad-options.json"
    options = (
        CadOptions.model_validate_json(options_path.read_text(encoding="utf-8"))
        if options_path.exists()
        else CadOptions()
    )
    if not math.isfinite(options.heal_tolerance_m):
        raise CaseError("Healing tolerance must be finite.")
    occ = gmsh.model.occ
    # In a fresh Gmsh 4.15.2 process the IGES reader rejects explicit target
    # units before OCCT's unit dictionary is initialized. Its default reader
    # converts declared IGES units to OCCT millimeters; normalize that to SI.
    # STEP declares its own units. Convert directly in the reader: importing
    # millimetres and then dilating an already trimmed solid can damage OCCT
    # edge/surface consistency on thin curved features (including Vulcan).
    target_units = "m" if request.shape == "step" else ("mm" if request.shape == "iges" else request.step_units)
    gmsh.option.setString(
        "Geometry.OCCTargetUnit",
        (
            ""
            if request.shape == "iges"
            else {"m": "M", "mm": "MM", "cm": "CM", "in": "INCH"}[target_units]
        ),
    )
    occ.importShapes(str(folder / CAD_FILES[request.shape]), highestDimOnly=False)
    occ.synchronize()
    entities = gmsh.model.getEntities()
    top = [p for p in entities if p[0] == max((v[0] for v in entities), default=0)]
    scale = {"m": 1.0, "mm": 0.001, "cm": 0.01, "in": 0.0254}[target_units]
    if top and scale != 1.0:
        occ.dilate(top, 0, 0, 0, scale, scale, scale)
        occ.synchronize()
    before = len(gmsh.model.getEntities(3))
    volume_before = sum(occ.getMass(3, tag) for _, tag in gmsh.model.getEntities(3))
    if options.heal:
        occ.healShapes(
            tolerance=options.heal_tolerance_m,
            fixDegenerated=True,
            fixSmallEdges=False,
            fixSmallFaces=False,
            sewFaces=True,
            makeSolids=True,
        )
        occ.synchronize()
    bodies = []
    for i, (_, tag) in enumerate(sorted(gmsh.model.getEntities(3))):
        bodies.append(
            {
                "index": i,
                "tag": tag,
                "name": gmsh.model.getEntityName(3, tag) or f"Body {i + 1}",
                "bounds_m": list(gmsh.model.getBoundingBox(3, tag)),
                "volume_m3": occ.getMass(3, tag),
                "faces": len(gmsh.model.getBoundary([(3, tag)], oriented=False)),
            }
        )
    info = {
        "schema_version": "1.0",
        "kind": "cad_inspection",
        "units": "SI",
        "source_units": (
            "embedded" if request.shape in {"step", "iges"} else request.step_units
        ),
        "requested_units": request.step_units,
        "normalization_target_units": target_units,
        "unit_policy": (
            "declared IGES units to OCCT millimeters to SI"
            if request.shape == "iges"
            else (
                "STEP embedded units directly to SI"
                if request.shape == "step"
                else "unitless BREP interpreted using selected source units"
            )
        ),
        "source_sha256": hashlib.sha256(
            (folder / CAD_FILES[request.shape]).read_bytes()
        ).hexdigest(),
        "source_format": request.shape,
        "bodies": bodies,
        "body_count": len(bodies),
        "surface_count": len(gmsh.model.getEntities(2)),
        "healing": options.model_dump(mode="json"),
        "body_count_before_healing": before,
        "volume_before_healing_m3": volume_before,
        "volume_after_healing_m3": sum(b["volume_m3"] for b in bodies),
    }
    if request.shape == "step":
        from .component_materials import structural_identity
        channels = structural_identity(
            (folder / CAD_FILES["step"]).read_bytes(), bodies,
            lambda tag: occ.getCenterOfMass(3, tag))
        if channels is not None:
            info["helix_channels"] = channels
    (folder / "cad-inspection.json").write_text(
        json.dumps(info, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )
    return options, info


def select_body(gmsh, options, info):
    bodies = info["bodies"]
    index = options.body_index
    if index is None:
        if len(bodies) != 1:
            raise CaseError(
                f"CAD contains {len(bodies)} solid bodies. Inspect CAD and select one watertight solid body; assemblies and open surface models cannot be solved as one body."
            )
        index = 0
    if index >= len(bodies):
        raise CaseError("Selected CAD body does not exist; inspect CAD again.")
    selected = (3, bodies[index]["tag"])
    keep = {selected}
    pending = [selected]
    while pending:
        entity = pending.pop()
        if entity[0] == 0:
            continue
        for child in gmsh.model.getBoundary([entity], combined=False, oriented=False):
            child = tuple(child)
            if child not in keep:
                keep.add(child)
                pending.append(child)
    for dim in [3, 2, 1, 0]:
        others = [tuple(v) for v in gmsh.model.getEntities(dim) if tuple(v) not in keep]
        if others:
            gmsh.model.occ.remove(others, recursive=False)
            gmsh.model.occ.synchronize()
    return index


def inspect_cad(
    request, source, output="runs", *, heal=False, timeout_s=120, cancel_event=None,
    preview=False, progress_path=None
):
    from .solid_meshing import mesh_solid

    return mesh_solid(
        request,
        output,
        cad_file=source,
        heal=heal,
        timeout_s=timeout_s,
        cancel_event=cancel_event,
        _inspect_only=True, preview=preview, progress_path=progress_path,
    )
