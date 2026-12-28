"""Headless commands and the default standalone desktop entry point."""

import argparse
import json
from pathlib import Path
import sys

from pydantic import ValidationError

from . import __version__
from .geometry import GeometryRequest, generate_geometry_mesh
from .beam_archives import read_beam_run, export_beam_run, export_beam_csv, export_beam_elements_csv
from .beams import BeamCantilever, beam_reference
from .mystran_beams import export_beam, check_mystran_beam
from .archives import read_run
from .cases import rectangular_case
from .integrations import integration_inventory
from .inspection import locate_element, probe_element
from .io import export_run, export_study, export_project_study, read_case, read_utf8_text, write_case
from .models import AnalysisCase, CaseError, SolveError
from .mystran import export_mystran
from .mystran_native import check_mystran
from .reporting import summarize_result
from .service import solve_case
from .studies import StudyRequest, run_mesh_study
from .project_studies import ProjectStudyRequest, run_project_study
from .gmsh_import import import_gmsh, UNIT_SCALE
from .mesh import MeshDefinition, read_mesh, write_mesh
from .regions import MeshProject, build_region_case, read_mesh_project


def _selected_backend(args, *, default_backend="solidspy"):
    selected = args.backend or default_backend
    if selected == "mystran":
        from .backends.mystran import MystranBackend
        return MystranBackend(executable=args.executable, timeout_s=args.timeout, diagnostics_root=args.output)
    if selected == "kratos":
        from .backends.kratos import KratosBackend
        return KratosBackend(python=args.executable, timeout_s=args.timeout, diagnostics_root=args.output)
    if args.executable is not None or args.timeout != 120:
        raise CaseError("--executable and --timeout configure only --backend mystran or kratos.")
    return selected


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="anvil", description="ANVIL standalone structural workbench")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv == ["--version"]:
        # Allow build identification without loading any command registrars.
        parser.parse_args(argv)
    subs = parser.add_subparsers(dest="command")
    subs.add_parser("gui", help="Open the desktop workbench (also the default)")
    from .engineering_cli import configure,dispatch
    from .structural import StructuralCase
    from .thermal import ThermalCase
    from .transfer import PressureSurface
    from .solid_eigen import SolidEigenRequest
    from .solid_nonlinear import SolidNonlinearRequest
    from .nonlinear_studies import NonlinearStudyRequest
    from .solids import SolidGeometry, SolidMesh, SolidCase
    from .coupling import CouplingReference
    configure(subs)
    from .contact_cli import configure as configure_contact, dispatch as dispatch_contact
    configure_contact(subs)
    from .solid_cli import configure as configure_solids, dispatch as dispatch_solids
    configure_solids(subs)
    from .coupling_cli import configure as configure_coupling, dispatch as dispatch_coupling
    configure_coupling(subs)
    from .fenics_thermal_cli import configure as configure_fenics, dispatch as dispatch_fenics
    configure_fenics(subs)
    from .moose_cli import configure as configure_moose, dispatch as dispatch_moose
    configure_moose(subs)
    inspect_kratos = subs.add_parser("inspect-kratos-run")
    inspect_kratos.add_argument("directory", type=Path)
    from .assembly_cli import configure as configure_assemblies, dispatch as dispatch_assemblies
    from .assemblies import BondedAssemblyCase
    from .assembly_meshing import BondedBarRequest
    from .thermal_solids import SolidThermalCase
    from .thermal_solid_meshing import ThermalBarRequest
    from .thermal_solid_cli import configure as configure_thermal_solids, dispatch as dispatch_thermal_solids
    configure_assemblies(subs)
    configure_thermal_solids(subs)
    from .transient_thermal_cli import configure as configure_transient, dispatch as dispatch_transient
    from .transient_thermal import TransientThermalCase
    from .transient_thermal_meshing import TransientBarRequest
    from .transient_thermal_studies import TransientThermalStudy
    configure_transient(subs)
    from .forced_dynamics_cli import configure as configure_forced, dispatch as dispatch_forced
    configure_forced(subs)
    from .forced_dynamics import ForcedDynamicsRequest
    from .forced_dynamics_studies import ForcedModeStudy
    from .forced_time_studies import ForcedTimeStudy
    from .thermoelastic_cli import configure as configure_thermoelastic, dispatch as dispatch_thermoelastic
    from .thermoelastic_solids import ThermoelasticCase, ThermoelasticSetup
    configure_thermoelastic(subs)
    from .modal_cli import configure as configure_modal, dispatch as dispatch_modal
    from .modal_studies import ModalStudyRequest
    configure_modal(subs)
    from .prestressed_cli import configure as configure_prestressed, dispatch as dispatch_prestressed
    from .prestressed_modal import PrestressedModalRequest
    configure_prestressed(subs)
    from .structural_project_cli import configure as configure_structural, dispatch as dispatch_structural
    from .structural_projects import StructuralProject
    from .mesh_refinement import RefinedBoxGeometry
    configure_structural(subs)
    from .forced_joint_cli import configure as configure_joint, dispatch as dispatch_joint
    from .forced_joint_studies import ForcedJointStudy
    configure_joint(subs)
    from .harmonic_cli import configure as configure_harmonic, dispatch as dispatch_harmonic
    from .harmonic import HarmonicRequest
    configure_harmonic(subs)
    schema = subs.add_parser("schema", help="Print a versioned JSON schema")
    schema.add_argument("kind", choices=["case", "mesh", "project", "study", "project-study", "geometry", "beam", "structure", "thermal", "pressure", "solid", "solid-mesh", "solid-geometry", "refined-box", "solid-eigen", "modal-study", "prestressed-modal", "structural-project", "solid-nonlinear", "nonlinear-study", "bonded-assembly", "bonded-bar", "thermal-solid", "thermal-bar", "transient-thermal", "transient-bar", "thermal-timestep-study", "forced-response", "forced-mode-study", "forced-time-study", "forced-joint-study", "harmonic", "thermoelastic-solid", "thermoelastic-setup", "coupling", "interchange", "exchange-artifact", "workflow-project"], nargs="?", default="case")
    for name in ("beam-reference", "export-mystran-beam", "check-mystran-beam"):
        beam = subs.add_parser(name, help="Straight cantilever reference, input export or experimental native benchmark")
        beam.add_argument("beam", type=Path)
        if name != "beam-reference":
            beam.add_argument("--elements", action="store_true")
            beam.add_argument("--output", type=Path, default=Path("runs"))
        if name == "check-mystran-beam":
            beam.add_argument("--executable", type=Path, default=None)
            beam.add_argument("--timeout", type=float, default=120)
    mesher = subs.add_parser("mesh-geometry", help="Generate a named TRI3 mesh from an SI geometry recipe using optional Gmsh")
    mesher.add_argument("recipe", type=Path)
    mesher.add_argument("--output", type=Path, default=Path("runs"))
    mesher.add_argument("--timeout", type=float, default=120)
    importer = subs.add_parser("import-mesh", help="Import Gmsh 2.2 ASCII into an SI mesh document")
    importer.add_argument("source", type=Path)
    importer.add_argument("--units", choices=list(UNIT_SCALE), required=True)
    importer.add_argument("--output", type=Path, required=True)
    importer.add_argument("--overwrite", action="store_true")
    inspect = subs.add_parser("mesh-info", help="Inspect a saved SI mesh and its named regions")
    inspect.add_argument("mesh", type=Path)
    builder = subs.add_parser("build-case", help="Compile a mesh project into a solver case")
    builder.add_argument("project", type=Path)
    builder.add_argument("output", type=Path)
    builder.add_argument("--overwrite", action="store_true")
    project_solver = subs.add_parser("solve-project", help="Build, solve and archive a mesh project")
    project_solver.add_argument("project", type=Path)
    project_solver.add_argument("--output", type=Path, default=Path("runs"))
    project_solver.add_argument("--support-band", type=float, default=None)
    for name, document in (("export-mystran", "case"), ("export-mystran-project", "project")):
        exporter = subs.add_parser(name, help="Export a MYSTRAN membrane deck (does not run a solver)")
        exporter.add_argument(document, type=Path)
        exporter.add_argument("--output", type=Path, default=Path("runs"))
    for name, document in (("check-mystran", "case"), ("check-mystran-project", "project")):
        checker = subs.add_parser(name, help="Run experimental MYSTRAN 19 nodal comparison against SolidsPy")
        checker.add_argument(document, type=Path)
        checker.add_argument("--executable", type=Path, default=None)
        checker.add_argument("--elements", action="store_true", help="Check native TRI3 stress/strain and archive a passing review run")
        checker.add_argument("--timeout", type=float, default=120, help="Native solve timeout in seconds")
        checker.add_argument("--output", type=Path, default=Path("runs"))
    for name in ("inspect-beam-run", "copy-beam-run", "export-beam-csv", "export-beam-elements-csv"):
        reader = subs.add_parser(name, help="Verify, copy or export saved native beam nodal results without solving")
        reader.add_argument("run", type=Path)
        if name != "inspect-beam-run":
            reader.add_argument("--output", type=Path, required=True)
        if name in {"export-beam-csv", "export-beam-elements-csv"}:
            reader.add_argument("--overwrite", action="store_true")
    run_reader = subs.add_parser("inspect-run", help="Verify and summarize an exported run without solving")
    run_reader.add_argument("run", type=Path)
    probe = subs.add_parser("probe-run", help="Read raw global-XY element values from a verified run without solving")
    probe.add_argument("run", type=Path)
    probe_target = probe.add_mutually_exclusive_group(required=True)
    probe_target.add_argument("--element", type=int, help="Zero-based case element ID")
    probe_target.add_argument("--point-m", type=float, nargs=2, metavar=("X", "Y"),
                              help="Reference global-XY point in metres (ties use lowest element ID)")
    integrations = subs.add_parser("integrations", help="Show implemented and planned integrations")
    integrations.add_argument("--json", action="store_true")
    demo = subs.add_parser("demo", help="Write a cantilever or exact tension benchmark case")
    demo.add_argument("path", type=Path)
    demo.add_argument("--mode", choices=["cantilever", "tension"], default="cantilever")
    demo.add_argument("--overwrite", action="store_true")
    converge = subs.add_parser("converge", help="Run a generated-plate mesh study from a study JSON file")
    converge.add_argument("study", type=Path)
    converge.add_argument("--output", type=Path, default=Path("runs"))
    project_converge = subs.add_parser("converge-project", help="Refine and solve a mesh project from a study JSON file")
    project_converge.add_argument("study", type=Path)
    project_converge.add_argument("--output", type=Path, default=Path("runs"))
    for name in ("validate", "solve"):
        command = subs.add_parser(name)
        command.add_argument("case", type=Path)
        if name == "solve":
            command.add_argument("--output", type=Path, default=Path("runs"), help="Parent directory for a unique run folder")
            command.add_argument("--backend", default="solidspy", help="solidspy (default), mystran or kratos")
            command.add_argument("--support-band", type=float, default=None,
                                 help="Stress reporting exclusion distance in metres; default is 10%% of smaller model span")
    for solver in (project_solver, subs.choices["solve"], converge, project_converge):
        if solver in (converge, project_converge):
            solver.add_argument("--backend", default=None, help="Override the study solver: solidspy, mystran or kratos")
        if solver is project_solver:
            solver.add_argument("--backend", default="solidspy", help="solidspy (default), mystran or kratos")
        solver.add_argument("--executable", type=Path, default=None, help="MYSTRAN executable or Kratos Python; alternatively set ANVIL_MYSTRAN_EXECUTABLE/ANVIL_KRATOS_PYTHON")
        solver.add_argument("--timeout", type=float, default=120, help="Native solve timeout in seconds")
    args = parser.parse_args(argv)
    try:
        harmonic_exit = dispatch_harmonic(args)
        if harmonic_exit is not None:
            return harmonic_exit
        joint_exit = dispatch_joint(args)
        if joint_exit is not None:
            return joint_exit
        forced_exit = dispatch_forced(args)
        if forced_exit is not None:
            return forced_exit
        transient_exit = dispatch_transient(args)
        if transient_exit is not None:
            return transient_exit
        contact_exit = dispatch_contact(args)
        if contact_exit is not None:
            return contact_exit
        structural_exit = dispatch_structural(args)
        if structural_exit is not None:
            return structural_exit
        prestressed_exit = dispatch_prestressed(args)
        if prestressed_exit is not None:
            return prestressed_exit
        modal_exit = dispatch_modal(args)
        if modal_exit is not None:
            return modal_exit
        thermoelastic_exit = dispatch_thermoelastic(args)
        if thermoelastic_exit is not None:
            return thermoelastic_exit
        thermal_exit = dispatch_thermal_solids(args)
        if thermal_exit is not None:
            return thermal_exit
        assembly_exit = dispatch_assemblies(args)
        if assembly_exit is not None:
            return assembly_exit
        moose_exit = dispatch_moose(args)
        if moose_exit is not None:
            return moose_exit
        if args.command == "inspect-kratos-run":
            from .kratos_native import inspect_kratos_run
            loaded = inspect_kratos_run(args.directory)
            print(json.dumps({"report": loaded["report"], "result": loaded["result"].model_dump()}, indent=2))
            return 0
        fenics_exit = dispatch_fenics(args)
        if fenics_exit is not None:
            return fenics_exit
        coupling_exit=dispatch_coupling(args)
        if coupling_exit is not None:return coupling_exit
        solid_exit=dispatch_solids(args)
        if solid_exit is not None:return solid_exit
        engineering_exit=dispatch(args)
        if engineering_exit is not None:return engineering_exit
        if args.command in (None, "gui"):
            from .gui import main as gui_main
            gui_main()
        elif args.command == "schema":
            from .interchange import InterchangeRequest
            from .workflow import ExchangeArtifact, WorkflowProject
            contract = {"case": AnalysisCase, "mesh": MeshDefinition, "project": MeshProject, "study": StudyRequest, "project-study": ProjectStudyRequest, "geometry": GeometryRequest, "beam": BeamCantilever, "structure": StructuralCase, "thermal": ThermalCase, "pressure": PressureSurface, "solid-nonlinear": SolidNonlinearRequest, "nonlinear-study": NonlinearStudyRequest, "bonded-assembly": BondedAssemblyCase, "bonded-bar": BondedBarRequest, "thermal-solid": SolidThermalCase, "thermal-bar": ThermalBarRequest, "transient-thermal": TransientThermalCase, "transient-bar": TransientBarRequest, "thermal-timestep-study": TransientThermalStudy, "forced-response": ForcedDynamicsRequest, "forced-mode-study": ForcedModeStudy, "forced-time-study": ForcedTimeStudy, "forced-joint-study": ForcedJointStudy, "harmonic": HarmonicRequest, "thermoelastic-solid": ThermoelasticCase, "thermoelastic-setup": ThermoelasticSetup, "prestressed-modal": PrestressedModalRequest, "structural-project": StructuralProject, "modal-study": ModalStudyRequest, "solid-eigen": SolidEigenRequest, "solid": SolidCase, "solid-mesh": SolidMesh, "solid-geometry": SolidGeometry, "refined-box": RefinedBoxGeometry, "coupling": CouplingReference, "interchange": InterchangeRequest, "exchange-artifact": ExchangeArtifact, "workflow-project": WorkflowProject}[args.kind]
            print(json.dumps(contract.model_json_schema(), indent=2))
        elif args.command in {"beam-reference", "export-mystran-beam", "check-mystran-beam"}:
            beam = BeamCantilever.model_validate_json(read_utf8_text(args.beam))
            if args.command == "beam-reference":
                print(json.dumps(beam_reference(beam), indent=2))
            elif args.command == "export-mystran-beam":
                folder = export_beam(beam, args.output, include_elements=args.elements)
                print(json.dumps({"export_directory": str(folder), "status": "export_only", "native_solver_executed": False}, indent=2))
            else:
                checked = check_mystran_beam(beam, args.output, executable=args.executable, timeout_s=args.timeout, include_elements=args.elements)
                print(json.dumps({"check_directory": str(checked.directory), "status": checked.report["status"],
                                  "passed": checked.report["passed"], "checks": checked.report["checks"], "element_checks": checked.report.get("element_checks")}, indent=2))
                return 0 if checked.report['passed'] else 2
        elif args.command == "mesh-geometry":
            request = GeometryRequest.model_validate_json(read_utf8_text(args.recipe))
            generated = generate_geometry_mesh(request, args.output, timeout_s=args.timeout)
            print(json.dumps({"status": generated.report["status"], "meshing_directory": str(generated.directory),
                              "project": str(generated.directory/"mesh-project.json"),
                              "checks": generated.report["checks"], "warnings": generated.report["warnings"]}, indent=2))
        elif args.command == "import-mesh":
            mesh = import_gmsh(args.source, units=args.units)
            print(write_mesh(mesh, args.output, overwrite=args.overwrite))
        elif args.command == "mesh-info":
            mesh = read_mesh(args.mesh)
            print(json.dumps({"name": mesh.name, "units": mesh.units, "nodes": len(mesh.nodes), "triangles": len(mesh.triangles),
                              "node_regions": {n: len(v) for n, v in mesh.node_regions.items()},
                              "edge_regions": {n: len(v) for n, v in mesh.edge_regions.items()},
                              "element_regions": {n: len(v) for n, v in mesh.element_regions.items()},
                              "source": mesh.source.model_dump() if mesh.source else None}, indent=2))
        elif args.command == "build-case":
            print(write_case(build_region_case(read_mesh_project(args.project)), args.output, overwrite=args.overwrite))
        elif args.command == "solve-project":
            project = read_mesh_project(args.project)
            case = build_region_case(project)
            result = solve_case(case, backend=_selected_backend(args))
            folder = export_run(case, result, args.output, support_exclusion_distance_m=args.support_band, mesh_project=project)
            print(json.dumps({"run_directory": str(folder.resolve()), "backend": result.backend, "max_displacement_m": result.max_displacement_m,
                              "max_von_mises_pa": result.max_von_mises_pa, "case_sha256": result.case_sha256}, indent=2))
        elif args.command in {"inspect-beam-run", "copy-beam-run", "export-beam-csv", "export-beam-elements-csv"}:
            loaded = read_beam_run(args.run)
            if args.command == "copy-beam-run":
                print(json.dumps({"run_directory": str(export_beam_run(loaded, args.output)), "status": "verified_beam_run"}, indent=2))
            elif args.command in {"export-beam-csv", "export-beam-elements-csv"}:
                print((export_beam_csv if args.command == "export-beam-csv" else export_beam_elements_csv)(loaded, args.output, overwrite=args.overwrite))
            else:
                print(json.dumps({"run_directory": str(loaded.directory), "beam_name": loaded.beam.name,
                                  "beam_sha256": loaded.report['beam_sha256'], "backend": "mystran",
                                  "backend_version": loaded.report['native_version'], "application_version": loaded.report['application_version'],
                                  "nodes": loaded.beam.elements+1, "elements": loaded.beam.elements,
                                  "tip_displacement_6dof": loaded.nodal.displacement_6dof[-1],
                                  "root_reaction_6dof": loaded.nodal.spc_force_6dof[0],
                                  "external_work_energy_j": loaded.report['external_work_energy_j'],
                                  "checks": loaded.report['checks']}, indent=2))
        elif args.command == "probe-run":
            loaded = read_run(args.run)
            element = args.element
            if args.point_m is not None:
                element = locate_element(loaded.case, args.point_m)
                if element is None:
                    raise CaseError("Reference point is outside the retained mesh.")
            print(probe_element(loaded.case, loaded.result, element).model_dump_json(indent=2))
        elif args.command == "inspect-run":
            loaded = read_run(args.run)
            print(json.dumps({"run_directory": str(loaded.directory), "case_name": loaded.case.name,
                "case_sha256": loaded.result.case_sha256, "nodes": len(loaded.case.nodes), "elements": len(loaded.case.triangles),
                "application_version": loaded.result.application_version, "backend": loaded.result.backend,
                "backend_version": loaded.result.backend_version, "has_mesh_project": loaded.mesh_project is not None,
                "summary": loaded.summary.model_dump()}, indent=2))
        elif args.command in {"export-mystran", "export-mystran-project"}:
            project = read_mesh_project(args.project) if args.command == "export-mystran-project" else None
            case = build_region_case(project) if project is not None else read_case(args.case)
            folder = export_mystran(case, args.output, mesh_project=project)
            print(json.dumps({"export_directory": str(folder.resolve()), "status": "export_only",
                              "native_solver_executed": False, "deck": "model.bdf"}, indent=2))
        elif args.command in {"check-mystran", "check-mystran-project"}:
            project = read_mesh_project(args.project) if args.command == "check-mystran-project" else None
            case = build_region_case(project) if project is not None else read_case(args.case)
            checked = check_mystran(case, args.output, executable=args.executable,
                                    timeout_s=args.timeout, mesh_project=project, include_elements=args.elements)
            payload = {"check_directory": str(checked.directory), "status": checked.report["status"],
                       "passed": checked.report["passed"], "native_version": checked.report["native_version"],
                       "checks": checked.report["checks"]}
            if args.elements:
                payload["element_checks"] = checked.report["element_checks"]
                if "review_run_directory" in checked.report:
                    payload["review_run_directory"] = str(checked.directory/checked.report["review_run_directory"])
            print(json.dumps(payload, indent=2))
            return 0 if checked.report["passed"] else 2
        elif args.command == "integrations":
            entries = integration_inventory()
            if args.json:
                print(json.dumps(entries, indent=2))
            else:
                for entry in entries:
                    state = "installed" if entry["available"] else "unavailable"
                    if entry["status"] == "export_only":
                        state = "input export available; native solver unavailable"
                    if entry["name"] == "MYSTRANSolver":
                        state = "native solve and comparison checks; executable/version checked on solve"
                    if entry["name"] == "Gmsh":
                        state = "pinned package installed; native library checked on generation" if entry["available"] else "pinned optional package unavailable"
                    print(f'{entry["name"]}: {entry["status"]} ({state}) — {entry["role"]}')
        elif args.command == "demo":
            print(write_case(rectangular_case(mode=args.mode), args.path, overwrite=args.overwrite))
        elif args.command == "validate":
            case = read_case(args.case)
            print(f"Valid {case.analysis}: {len(case.nodes)} nodes, {len(case.triangles)} triangles; SI units.")
        elif args.command == "solve":
            case = read_case(args.case)
            result = solve_case(case, backend=_selected_backend(args))
            summary = summarize_result(case, result, support_exclusion_distance_m=args.support_band)
            folder = export_run(case, result, args.output, support_exclusion_distance_m=args.support_band)
            print(json.dumps({"run_directory": str(folder.resolve()), "backend": result.backend,
                              "max_displacement_m": result.max_displacement_m,
                              "max_von_mises_pa": result.max_von_mises_pa,
                              "max_abs_ux_m": summary.max_abs_ux_m,
                              "max_abs_uy_m": summary.max_abs_uy_m,
                              "support_exclusion_distance_m": summary.support_exclusion_distance_m,
                              "global_peak_in_support_band": summary.global_peak_in_support_band,
                              "away_from_supports_max_von_mises_pa": summary.away_from_supports_max_von_mises_pa,
                              "free_residual_relative": result.free_residual_relative,
                              "force_balance_relative": result.force_balance_relative,
                              "moment_balance_relative": result.moment_balance_relative}, indent=2))
        elif args.command == "converge-project":
            request = ProjectStudyRequest.model_validate_json(read_utf8_text(args.study))
            request = ProjectStudyRequest.model_validate(dict(request.model_dump(), backend=args.backend or request.backend))
            backend = _selected_backend(args, default_backend=request.backend)
            def project_progress(row):
                change = "—" if row.metric_change_relative is None else f"{row.metric_change_relative:.3%}"
                print(f"[{row.backend} {row.backend_version}] Level {row.level}: {row.nodes} nodes, {row.elements} elements; "
                      f"{request.metric}={getattr(row, request.metric):.8g}; change={change}", file=sys.stderr)
            run = run_project_study(request, backend=backend, progress=project_progress)
            folder = export_project_study(run, args.output)
            print(json.dumps({"study_directory": str(folder.resolve()), "backend": run.report.request.backend, "stop_reason": run.report.stop_reason,
                              "failure": run.report.failure, "failed_level": run.report.failed_level,
                              "completed_levels": len(run.report.levels), "warnings": run.report.warnings}, indent=2))
            return 2 if run.report.stop_reason == "solver_failed" else 0
        elif args.command == "converge":
            request = StudyRequest.model_validate_json(read_utf8_text(args.study))
            request = StudyRequest.model_validate(dict(request.model_dump(), backend=args.backend or request.backend))
            backend = _selected_backend(args, default_backend=request.backend)
            def progress(row):
                change = "—" if row.metric_change_relative is None else f"{row.metric_change_relative:.3%}"
                print(f"[{row.backend} {row.backend_version}] Level {row.level}: {row.nx} × {row.ny}, {row.elements} elements; "
                      f"{request.metric}={getattr(row, request.metric):.8g}; change={change}", file=sys.stderr)
            run = run_mesh_study(request, backend=backend, progress=progress)
            folder = export_study(run, args.output)
            print(json.dumps({"study_directory": str(folder.resolve()), "backend": run.report.request.backend, "stop_reason": run.report.stop_reason,
                              "failure": run.report.failure, "failed_level": run.report.failed_level,
                              "completed_levels": len(run.report.levels), "warnings": run.report.warnings}, indent=2))
            return 2 if run.report.stop_reason == "solver_failed" else 0
        return 0
    except (OSError, ValidationError, CaseError, SolveError, ImportError) as exc:
        print(f"ANVIL: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
