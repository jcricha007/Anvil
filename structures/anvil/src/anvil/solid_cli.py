"""Headless 3D workflows using the same services as the desktop and future hosts."""

import json
from pathlib import Path
from .io import read_utf8_text, write_json_record
from .solids import SolidGeometry, SolidMesh, SolidCase, solid_preset


def configure(subs):
    from .nonlinear_cli import configure as configure_nonlinear
    configure_nonlinear(subs)
    from .eigen_cli import configure as configure_eigen
    configure_eigen(subs)
    subs.add_parser("solid-gui", help="Open the embedded Qt/PyVista 3D workbench")
    p = subs.add_parser("mesh-printed", help="Mesh a HELIX printed component and check mass")
    p.add_argument("manifest", type=Path)
    p.add_argument("--part")
    p.add_argument("--output", type=Path, default=Path("runs"))
    p.add_argument("--size-mm", type=float)
    p.add_argument("--timeout", type=float, default=120)
    p.add_argument("--young-gpa", type=float)
    p.add_argument("--poisson", type=float)
    p.add_argument("--cantilever-n", type=float, help="Clamp xmin and load xmax in Z for screening")
    p.add_argument("--executable", type=Path)
    p.add_argument("--print-card", type=Path, help="Use directional stiffness and limits with --cantilever-n")
    p = subs.add_parser("solve-print", help="Apply a print card to a matching solid mesh and loads")
    p.add_argument("manifest", type=Path)
    p.add_argument("request", type=Path, help="SolidCase providing mesh and boundary conditions")
    p.add_argument("card", type=Path)
    p.add_argument("--output", type=Path, default=Path("runs"))
    p.add_argument("--timeout", type=float, default=120)
    p.add_argument("--executable", type=Path)
    p = subs.add_parser("print-opening", help="Run a symmetric Mode I delamination coupon")
    p.add_argument("card", type=Path)
    p.add_argument("test", type=Path)
    p = subs.add_parser("print-coupons", help="Create a blank coupon file or compare deposited properties")
    p.add_argument("card", type=Path)
    target = p.add_mutually_exclusive_group(required=True)
    target.add_argument("--template", type=Path)
    target.add_argument("--measurements", type=Path)
    p = subs.add_parser("inspect-print", help="Replay checked directional results and limits")
    p.add_argument("run", type=Path)
    from .interchange_cli import configure as configure_interchange

    configure_interchange(subs)
    p = subs.add_parser(
        "mesh-solid",
        help="Generate SI quadratic tetrahedra from a box, cylinder or single-body STEP",
    )
    p.add_argument("geometry", type=Path)
    p.add_argument("--step", type=Path)
    p.add_argument("--cad", type=Path)
    p.add_argument("--body", type=int)
    p.add_argument("--heal", action="store_true")
    p.add_argument("--output", type=Path, default=Path("runs"))
    p.add_argument("--timeout", type=float, default=120)
    p = subs.add_parser("mesh-quality", help="Inspect C3D10 quality from a mesh file or replay a refined mesh directory")
    p.add_argument("mesh", type=Path)
    p.add_argument("--csv", type=Path)
    p = subs.add_parser("acceptance-mesh-refinement")
    p.add_argument("--output", type=Path, default=Path("runs"))
    p.add_argument("--executable", type=Path)
    p = subs.add_parser(
        "solid-demo",
        help="Build a tension or cantilever request from a generated solid mesh",
    )
    p.add_argument("mesh", type=Path)
    p.add_argument("--mode", choices=["tension", "cantilever"], default="cantilever")
    p.add_argument("--force", type=float, default=-100.0)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--overwrite", action="store_true")
    for command in ["solve-solid", "export-calculix"]:
        p = subs.add_parser(command)
        p.add_argument("request", type=Path)
        p.add_argument("--output", type=Path, default=Path("runs"))
        if command == "solve-solid":
            p.add_argument("--executable", type=Path)
            p.add_argument("--timeout", type=float, default=120)
    for command in [
        "inspect-solid-run",
        "copy-solid-run",
        "export-solid-csv",
        "export-solid-vtu",
        "view-solid-run",
    ]:
        p = subs.add_parser(command)
        p.add_argument("run", type=Path)
        if command in ["copy-solid-run", "export-solid-csv", "export-solid-vtu"]:
            p.add_argument("--output", type=Path, required=True)
        if command == "view-solid-run":
            p.add_argument("--screenshot", type=Path)
    p = subs.add_parser("solid-study")
    p.add_argument("geometry", type=Path)
    p.add_argument("--step", type=Path)
    p.add_argument("--cad", type=Path)
    p.add_argument("--body", type=int)
    p.add_argument("--heal", action="store_true")
    p.add_argument("--mode", choices=["tension", "cantilever"], default="cantilever")
    p.add_argument("--force", type=float, default=-100.0)
    p.add_argument("--levels", type=int, default=3)
    p.add_argument("--executable", type=Path)
    p.add_argument("--timeout", type=float, default=120)
    p.add_argument("--output", type=Path, default=Path("runs"))
    p = subs.add_parser(
        "acceptance-solids",
        help="Run native CalculiX tension, pressure and three-mesh cantilever benchmarks",
    )
    p.add_argument("--executable", type=Path)
    p.add_argument("--require-native", action="store_true")
    p.add_argument("--output", type=Path, default=Path("runs"))


def dispatch(a):
    from .nonlinear_cli import dispatch as dispatch_nonlinear
    nonlinear = dispatch_nonlinear(a)
    if nonlinear is not None:
        return nonlinear
    from .eigen_cli import dispatch as dispatch_eigen
    eigen = dispatch_eigen(a)
    if eigen is not None:
        return eigen
    from .interchange_cli import dispatch as dispatch_interchange

    handled = dispatch_interchange(a)
    if handled is not None:
        return handled
    cmd = a.command
    if cmd == "solid-gui":
        from .solid_qt_ui import main

        return main([])
    elif cmd == "solve-print":
        from .print_strength import PrintRequest, read_card, solve, summary
        from .printed_cad import read_printed

        card = read_card(a.card)
        rows = read_printed(a.manifest)
        part = next((r for r in rows.values() if r["sha256"] == card.step_sha256), None)
        if part is None:
            raise ValueError("The print card belongs to another STEP or assignment.")
        request = PrintRequest(base=SolidCase.model_validate_json(read_utf8_text(a.request)),
                               part=part, card=card)
        payload = summary(solve(request, a.output, executable=a.executable, timeout_s=a.timeout))
    elif cmd == "print-opening":
        from .print_opening import OpeningTest, run
        from .print_strength import read_card
        if a.test.stat().st_size > 65536:
            raise ValueError("Use an opening coupon under 64 KiB.")
        payload = run(read_card(a.card), OpeningTest.model_validate_json(read_utf8_text(a.test)))
    elif cmd == "print-coupons":
        from .print_strength import read_card
        from .print_coupons import compare, template
        card = read_card(a.card)
        if a.template:
            with a.template.open("x", encoding="utf-8") as stream:
                json.dump(template(card), stream, indent=2)
            payload = {"template": str(a.template)}
        else:
            payload = compare(card, a.measurements)
    elif cmd == "inspect-print":
        from .print_strength import summary
        payload = summary(a.run)
    elif cmd == "mesh-printed":
        from .printed_cad import study
        payload = study(a)
    elif cmd == "mesh-solid":
        from .solid_meshing import mesh_solid

        from .mesh_refinement import geometry_recipe, RefinedBoxGeometry, read_refined_mesh
        recipe = geometry_recipe(json.loads(read_utf8_text(a.geometry)))
        path = mesh_solid(
            recipe,
            a.output,
            step_file=a.step,
            cad_file=a.cad,
            body_index=a.body,
            heal=a.heal,
            timeout_s=a.timeout,
        )
        payload = {"mesh_directory": str(path), "mesh": str(path / "mesh.json")}
        if isinstance(recipe,RefinedBoxGeometry):
            _,evidence = read_refined_mesh(path, expected=recipe)
            payload.update(quality=str(path/"quality.json"), faces=evidence["faces"])
    elif cmd == "mesh-quality":
        from .mesh_quality import mesh_quality, export_quality_csv
        from .mesh_refinement import read_refined_mesh
        faces = {}
        if a.mesh.is_dir():
            _, evidence = read_refined_mesh(a.mesh)
            quality, faces = evidence["quality"], evidence["faces"]
        else:
            quality = mesh_quality(SolidMesh.model_validate_json(read_utf8_text(a.mesh)))
        payload = {k:v for k,v in quality.items() if k!="fields"}
        if faces:payload["faces"]=faces
        if a.csv:
            from .nonlinear_archives import _outside
            parent = a.mesh if a.mesh.is_dir() else a.mesh.parent
            dest = _outside(parent,a.csv) if (parent/"run.json").exists() else a.csv
            payload["csv"]=str(export_quality_csv(quality,dest))
    elif cmd == "acceptance-mesh-refinement":
        from .refinement_acceptance import refinement_acceptance
        payload = refinement_acceptance(a.output,executable=a.executable)
        print(json.dumps(payload,indent=2,allow_nan=False))
        return 0 if payload["passed"] else 2
    elif cmd == "solid-demo":
        mesh = SolidMesh.model_validate_json(read_utf8_text(a.mesh))
        case = solid_preset(mesh, a.mode, a.force)
        write_json_record(case, a.output, overwrite=a.overwrite)
        payload = {"request": str(a.output)}
    elif cmd in ["solve-solid", "export-calculix"]:
        from .calculix import solve_solid, export_solid_input

        case = SolidCase.model_validate_json(read_utf8_text(a.request))
        path = (
            solve_solid(case, a.output, executable=a.executable, timeout_s=a.timeout)
            if cmd == "solve-solid"
            else export_solid_input(case, a.output)
        )
        payload = {
            "directory": str(path),
            "status": (
                "physical_checks_passed" if cmd == "solve-solid" else "export_only"
            ),
        }
    elif cmd in ["inspect-solid-run", "copy-solid-run", "export-solid-csv"]:
        from .solid_archives import read_solid_run, copy_solid_run, export_solid_csv

        if cmd == "inspect-solid-run":
            loaded = read_solid_run(a.run)
            payload = {
                "directory": str(loaded["directory"]),
                "report": loaded["report"],
                "warnings": loaded["result"]["warnings"],
            }
        else:
            payload = {
                "directory": str(
                    (copy_solid_run if cmd == "copy-solid-run" else export_solid_csv)(
                        a.run, a.output
                    )
                )
            }
    elif cmd in ["view-solid-run", "export-solid-vtu"]:
        from .solid_viewer import view, export_solid_vtu

        if cmd == "view-solid-run":
            view(a.run, screenshot=a.screenshot)
            payload = {"directory": str(a.run)}
        else:
            payload = {"file": str(export_solid_vtu(a.run, a.output))}
    elif cmd in ["solid-study", "acceptance-solids"]:
        from .solid_studies import run_solid_study, solid_acceptance

        if cmd == "solid-study":
            path, report = run_solid_study(
                SolidGeometry.model_validate_json(read_utf8_text(a.geometry)),
                a.output,
                mode=a.mode,
                force_n=a.force,
                levels=a.levels,
                step_file=a.step,
                cad_file=a.cad,
                body_index=a.body,
                heal=a.heal,
                executable=a.executable,
                timeout_s=a.timeout,
            )
        else:
            path, report = solid_acceptance(
                a.output, executable=a.executable, require_native=a.require_native
            )
        payload = {
            "directory": str(path),
            **{
                k: v
                for k, v in report.items()
                if k not in {"files", "oversize_artifacts"}
            },
        }
        print(json.dumps(payload, indent=2))
        return (
            0
            if report.get("passed")
            or (
                cmd == "acceptance-solids"
                and not a.require_native
                and report.get("status") == "native_unavailable"
            )
            else 1
        )
    else:
        return None
    print(json.dumps(payload, indent=2))
    return 0
