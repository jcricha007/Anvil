"""Interchange CLI is the same API boundary used by the desktop and workflow hosts."""

import json
from pathlib import Path
from .io import read_utf8_text
from .models import CaseError


def configure(subs):
    p = subs.add_parser(
        "inspect-cad", help="Inspect STEP/IGES/BREP bodies in SI before meshing"
    )
    p.add_argument("source", type=Path)
    p.add_argument("--units", choices=["mm", "m", "cm", "in"], default="mm")
    p.add_argument("--heal", action="store_true")
    p.add_argument("--output", type=Path, default=Path("runs"))
    p.add_argument("--timeout", type=float, default=120)
    for name, help_text in [
        ("import-solid-mesh", "Import INP/MSH/VTU tetrahedra and named sets"),
        ("preview-surface", "Inspect STL/OBJ/PLY/3MF surface geometry"),
        ("mesh-surface", "Mesh a closed single surface shell as a quadratic FE volume"),
        (
            "import-solidworks",
            "Experimental Windows read-only SLDPRT/SLDASM to STEP bridge",
        ),
        ("import-ntop", "Run a prepared notebook through licensed nTop Automate"),
    ]:
        p = subs.add_parser(name, help=help_text)
        p.add_argument("source", type=Path)
        p.add_argument("--units", choices=["mm", "m", "cm", "in"], default="mm")
        p.add_argument("--output", type=Path, default=Path("runs"))
        p.add_argument("--timeout", type=float, default=120)
        if name == "mesh-surface":
            p.add_argument("--mesh-size", type=float, default=0.025)
        if name == "import-ntop":
            p.add_argument("--executable", type=Path)
            p.add_argument("--inputs", type=Path)
            p.add_argument("--export-input", default="ANVIL export path")
            p.add_argument("--export-name", default="export.inp")
    p = subs.add_parser(
        "inspect-import", help="Reopen a checked portable mesh/surface import archive"
    )
    p.add_argument("run", type=Path)
    p = subs.add_parser(
        "validate-workflow",
        help="Validate a future host schematic definition; does not execute solvers",
    )
    p.add_argument("project", type=Path)


def dispatch(a):
    from .interchange import InterchangeRequest, import_interchange, read_interchange

    if a.command == "inspect-cad":
        from .cad_import import inspect_cad, source_file
        from .solids import SolidGeometry

        _, kind = source_file(a.source)
        path = inspect_cad(
            SolidGeometry(shape=kind, step_units=a.units),
            a.source,
            a.output,
            heal=a.heal,
            timeout_s=a.timeout,
        )
        payload = {
            "directory": str(path),
            "geometry": json.loads(read_utf8_text(path / "cad-inspection.json")),
        }
    elif a.command in {
        "import-solid-mesh",
        "preview-surface",
        "mesh-surface",
        "import-solidworks",
        "import-ntop",
    }:
        mode = {
            "import-solid-mesh": "volume",
            "preview-surface": "surface",
            "import-solidworks": "solidworks",
            "import-ntop": "ntop",
            "mesh-surface": "surface-volume",
        }[a.command]
        options = {}
        if mode == "surface-volume":
            options["mesh_size_m"] = a.mesh_size
        elif mode == "ntop":
            options = dict(
                ntop_executable=str(a.executable) if a.executable else None,
                ntop_input_json=str(a.inputs) if a.inputs else None,
                ntop_export_input=a.export_input,
                ntop_export_name=a.export_name,
            )
        path = import_interchange(
            InterchangeRequest(
                mode=mode,
                source=str(a.source),
                units=a.units,
                timeout_s=a.timeout,
                **options
            ),
            a.output,
        )
        payload = {"directory": str(path), "kind": mode}
        if mode in {"volume", "surface-volume"}:
            payload["mesh"] = str(path / "mesh.json")
        elif mode == "solidworks":
            payload["step"] = str(path / "converted.step")
        elif mode == "ntop":
            report = json.loads(read_utf8_text(path / "run.json"))
            payload["export"] = str(path / report["export_name"])
        else:
            value = read_interchange(path)["value"]
            payload.update(
                {k: v for k, v in value.items() if k not in {"vertices", "triangles"}}
            )
    elif a.command == "inspect-import":
        loaded = read_interchange(a.run)
        payload = {
            "directory": str(loaded["directory"]),
            "artifact": loaded["artifact"].model_dump(mode="json"),
            "report": loaded["report"],
        }
    elif a.command == "validate-workflow":
        from .workflow import WorkflowProject

        project = WorkflowProject.model_validate_json(read_utf8_text(a.project))
        payload = {
            "valid": True,
            "name": project.name,
            "systems": len(project.systems),
            "links": len(project.links),
            "executed": False,
        }
    else:
        return None
    print(json.dumps(payload, indent=2, allow_nan=False))
    return 0
