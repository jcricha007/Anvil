"""Desktop-independent, bounded CAD/mesh exchanges and portable import archives."""

from typing import Literal
import hashlib, json, math, shutil, sys, zipfile
from pathlib import Path
from importlib.metadata import version
import numpy as np
from pydantic import Field, FiniteFloat
from .models import Record, CaseError
from .solids import SolidMesh
from .io import write_json_record
from .engineering_runs import new_run, seal_run
from .mystran_native import _execute, NativeCheckError
from .native_workspace import native_workspace
from .workflow import ExchangeArtifact
from .mesh_interchange import UNITS


class InterchangeRequest(Record):
    schema_version: Literal["1.0"] = "1.0"
    mode: Literal["volume", "surface", "surface-volume", "solidworks", "ntop"] = (
        "volume"
    )
    source: str = Field(min_length=1)
    units: Literal["m", "mm", "cm", "in"] = "mm"
    timeout_s: FiniteFloat = Field(default=120, gt=0, le=3600)
    mesh_size_m: FiniteFloat = Field(default=0.025, ge=1e-6, le=100)
    ntop_executable: str | None = None
    ntop_input_json: str | None = None
    ntop_export_input: str = Field(
        default="ANVIL export path", min_length=1, max_length=128
    )
    ntop_export_name: str = "export.inp"


def _surface(path, units):
    if version("trimesh") != "5.1.1":
        raise CaseError("Install interchange with trimesh==5.1.1.")
    import trimesh

    if path.suffix.lower() == ".3mf":
        with zipfile.ZipFile(path) as archive:
            if (
                len(archive.infolist()) > 1024
                or sum(v.file_size for v in archive.infolist()) > 256 * 1024**2
            ):
                raise CaseError("3MF expanded data exceeds the preview budget.")
    scene = trimesh.load_scene(
        str(path), process=False, skip_materials=True, resolver={}
    )
    mesh = scene.to_geometry()
    if not isinstance(mesh, trimesh.Trimesh) or not len(mesh.faces):
        raise CaseError("The surface file contains no triangle geometry.")
    if len(mesh.vertices) > 200000 or len(mesh.faces) > 200000:
        raise CaseError(
            "Surface preview exceeds 200,000 vertices or triangles; simplify the export."
        )
    actual_units = units
    if path.suffix.lower() == ".3mf":
        declared = scene.metadata.get("units", "millimeters")
        actual_units = {
            "millimeter": "mm",
            "millimeters": "mm",
            "centimeter": "cm",
            "centimeters": "cm",
            "meter": "m",
            "meters": "m",
            "inch": "in",
            "inches": "in",
        }.get(declared)
        if actual_units is None:
            raise CaseError("Unsupported embedded 3MF units.")
    vertices, inverse = np.unique(
        np.asarray(mesh.vertices), axis=0, return_inverse=True
    )
    triangles = inverse[np.asarray(mesh.faces)]
    mesh = trimesh.Trimesh(
        vertices=vertices * UNITS[actual_units], faces=triangles, process=False
    )
    if not np.isfinite(mesh.vertices).all():
        raise CaseError("Non-finite surface coordinates.")
    return {
        "schema_version": "1.0",
        "kind": "surface_preview",
        "units": "SI",
        "source_units": actual_units,
        "analysis_ready": False,
        "vertices": mesh.vertices.tolist(),
        "triangles": mesh.faces.tolist(),
        "watertight": bool(mesh.is_watertight),
        "winding_consistent": bool(mesh.is_winding_consistent),
        "components": int(mesh.body_count),
        "volume_m3": float(mesh.volume),
        "degenerate_triangles": int(np.count_nonzero(~mesh.nondegenerate_faces())),
        "duplicate_triangles": int(
            len(mesh.faces) - len(np.unique(np.sort(mesh.faces, axis=1), axis=0))
        ),
        "trimesh_version": version("trimesh"),
        "warnings": [
            "Surface inspection only: watertightness alone does not certify a valid FE volume mesh."
        ],
    }


def import_interchange(request, output="runs", *, cancel_event=None):
    request = InterchangeRequest.model_validate(request)
    if request.mode == "ntop":
        from .ntop_bridge import convert_ntop

        return convert_ntop(request, output, cancel_event=cancel_event)
    if request.mode == "solidworks":
        from .solidworks_bridge import convert_solidworks

        return convert_solidworks(
            request.source,
            output,
            timeout_s=request.timeout_s,
            cancel_event=cancel_event,
        )
    source = Path(request.source).expanduser()
    allowed = {
        "volume": {".inp", ".msh", ".vtu"},
        "surface": {".stl", ".obj", ".ply", ".3mf"},
        "surface-volume": {".stl", ".obj", ".ply", ".3mf"},
    }[request.mode]
    if (
        source.is_symlink()
        or not source.is_file()
        or source.suffix.lower() not in allowed
        or source.stat().st_size > 64 * 1024**2
    ):
        raise CaseError(
            "Choose a supported regular import file up to 64 MiB; export .ntop notebooks as STEP or FE mesh .inp."
        )
    folder = new_run(request, output, "interchange")
    report = {
        "schema_version": "1.0",
        "kind": "interchange",
        "passed": False,
        "mode": request.mode,
    }
    name = "source" + source.suffix.lower()
    try:
        (folder / name).write_bytes(source.read_bytes())
        with native_workspace(
            folder,
            report,
            root_env="ANVIL_IMPORT_WORK_ROOT",
            directory_name="anvil-import",
        ) as work:
            if work != folder:
                shutil.copyfile(folder / "request.json", work / "request.json")
                shutil.copyfile(folder / name, work / name)
            _execute(
                [sys.executable, "-m", "anvil.interchange", str(work)],
                work,
                request.timeout_s,
                "import",
                solver_name="Interchange",
                cancel_event=cancel_event,
            )
        result = (
            "mesh.json"
            if request.mode in {"volume", "surface-volume"}
            else "surface.json"
        )
        artifact = ExchangeArtifact(
            kind=(
                "volume_mesh"
                if request.mode in {"volume", "surface-volume"}
                else "surface_mesh"
            ),
            payload=result,
            sha256=hashlib.sha256((folder / result).read_bytes()).hexdigest(),
            parents={
                "source": hashlib.sha256((folder / name).read_bytes()).hexdigest()
            },
        )
        write_json_record(artifact, folder / "artifact.json")
        report.update(
            passed=True, source_sha256=artifact.parents["source"], payload=result
        )
        return folder
    except Exception as exc:
        detail = folder / "import-error.json"
        message = str(exc)
        if detail.is_file() and detail.stat().st_size <= 16384:
            try:
                message += (
                    ": " + json.loads(detail.read_text(encoding="utf-8"))["error"]
                )
            except (ValueError, KeyError):
                pass
        report["error"] = message
        raise NativeCheckError("Import failed: " + message, folder) from exc
    finally:
        seal_run(folder, report)


def read_interchange(path):
    root = Path(path).resolve(strict=True)
    if root.is_file():
        root = root.parent
    from .beam_archives import _bytes

    report = json.loads(_bytes(root / "run.json", 128 * 1024))
    if (
        not isinstance(report, dict)
        or report.get("schema_version") != "1.0"
        or report.get("mode") not in {"volume", "surface", "surface-volume"}
        or report.get("payload") not in {"mesh.json", "surface.json"}
        or report.get("kind") != "interchange"
        or report.get("passed") is not True
        or report.get("oversize_artifacts") != []
    ):
        raise CaseError("Only complete import archives can be reopened.")
    files = report.get("files", {})
    if (
        not isinstance(files, dict)
        or not {"request.json", "artifact.json", report.get("payload")} <= files.keys()
        or len(files) > 32
    ):
        raise CaseError("Invalid import inventory.")
    total = 0
    for name, sha in files.items():
        if (
            not isinstance(name, str)
            or Path(name).name != name
            or "/" in name
            or "\\" in name
        ):
            raise CaseError("Unsafe import payload path.")
        payload = _bytes(root / name)
        total += len(payload)
        if total > 512 * 1024**2 or hashlib.sha256(payload).hexdigest() != sha:
            raise CaseError("Import archive checksum or size mismatch.")
    artifact = ExchangeArtifact.model_validate_json(
        (root / "artifact.json").read_text(encoding="utf-8")
    )
    if artifact.payload != report["payload"] or artifact.parents.get(
        "source"
    ) != report.get("source_sha256"):
        raise CaseError("Import artifact binding mismatch.")
    payload = artifact.verify(root)
    request = InterchangeRequest.model_validate_json(
        (root / "request.json").read_text(encoding="utf-8")
    )
    if request.mode != report["mode"] or (
        request.mode in {"volume", "surface-volume"}
    ) != (report["payload"] == "mesh.json"):
        raise CaseError("Import request/report mode mismatch.")
    source = root / ("source" + Path(request.source).suffix.lower())
    if (
        source.name not in files
        or hashlib.sha256(_bytes(source)).hexdigest() != artifact.parents["source"]
    ):
        raise CaseError("Import source binding mismatch.")
    value = json.loads(payload.read_text(encoding="utf-8"))
    if request.mode in {"volume", "surface-volume"}:
        if artifact.kind != "volume_mesh":
            raise CaseError("Invalid volume artifact type.")
        value = SolidMesh.model_validate(value)
    else:
        if (
            artifact.kind != "surface_mesh"
            or value.get("kind") != "surface_preview"
            or value.get("analysis_ready") is not False
            or value.get("units") != "SI"
        ):
            raise CaseError("Invalid surface preview.")
        x, t = np.asarray(value["vertices"], dtype=float), np.asarray(
            value["triangles"]
        )
        if (
            x.ndim != 2
            or x.shape[1] != 3
            or not 3 <= len(x) <= 200000
            or not np.isfinite(x).all()
            or t.ndim != 2
            or t.shape[1] != 3
            or not 1 <= len(t) <= 200000
            or t.dtype.kind not in "iu"
            or t.min() < 0
            or t.max() >= len(x)
        ):
            raise CaseError("Invalid surface coordinates/connectivity.")
    return {
        "directory": root,
        "request": request,
        "artifact": artifact,
        "value": value,
        "report": report,
    }


def _worker(folder):
    request = InterchangeRequest.model_validate_json(
        (folder / "request.json").read_text(encoding="utf-8")
    )
    source = folder / ("source" + Path(request.source).suffix.lower())
    if request.mode in {"volume", "surface-volume"}:
        from .mesh_interchange import import_volume

        if request.mode == "surface-volume":
            from .surface_meshing import mesh_surface

            surface = _surface(source, request.units)
            mesh = mesh_surface(surface, request.mesh_size_m)
        else:
            mesh = import_volume(source, request.units)
        mesh.provenance["source_sha256"] = hashlib.sha256(
            source.read_bytes()
        ).hexdigest()
        write_json_record(mesh, folder / "mesh.json")
    else:
        (folder / "surface.json").write_text(
            json.dumps(_surface(source, request.units), indent=2, allow_nan=False)
            + "\n",
            encoding="utf-8",
        )


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    try:
        _worker(folder)
    except Exception as exc:
        (folder / "import-error.json").write_text(
            json.dumps({"error": str(exc)[:4000]}), encoding="utf-8"
        )
        raise
