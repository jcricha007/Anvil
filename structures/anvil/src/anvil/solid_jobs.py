"""Desktop-independent job target; workers capture only inputs and queues."""

from .solids import SolidMesh
from .io import read_utf8_text


def solid_worker(messages, action, request, root, options):
    try:
        if action == "import":
            from .interchange import (
                InterchangeRequest,
                import_interchange,
                read_interchange,
            )

            path = import_interchange(request, root, **options)
            if request.mode == "solidworks":
                value = {"kind": "cad-export", "cad_file": str(path / "converted.step")}
            elif request.mode == "ntop":
                import json
                from pathlib import Path
                from .cad_import import CAD_SUFFIXES

                report = json.loads(read_utf8_text(path / "run.json"))
                exported = path / report["export_name"]
                if exported.suffix.lower() in CAD_SUFFIXES:
                    value = {"kind": "cad-export", "cad_file": str(exported)}
                else:
                    mode = (
                        "volume"
                        if exported.suffix.lower() in {".inp", ".msh", ".vtu"}
                        else "surface"
                    )
                    path = import_interchange(
                        InterchangeRequest(
                            mode=mode,
                            source=str(exported),
                            units=request.units,
                            timeout_s=request.timeout_s,
                        ),
                        root,
                        **options,
                    )
                    loaded = read_interchange(path)
                    value = {
                        "kind": mode,
                        "value": loaded["value"],
                        "source_file": str(path / ("source" + exported.suffix.lower())),
                        "units": request.units,
                    }
            else:
                loaded = read_interchange(path)
                from pathlib import Path

                value = {
                    "kind": (
                        "volume" if request.mode == "surface-volume" else request.mode
                    ),
                    "value": loaded["value"],
                    "source_file": str(
                        path / ("source" + Path(request.source).suffix.lower())
                    ),
                    "units": request.units,
                }
        elif action == "print-static":
            from .print_strength import solve, reopen

            path = solve(request, root, **options)
            value = reopen(path)
        elif action == "thermoelastic":
            from .thermoelastic_solids import solve_thermoelastic
            from .thermoelastic_review import ThermoelasticReview
            from .io import case_digest
            from .mystran_native import NativeCheckError

            options = dict(options)
            thermal_directory = options.pop("thermal_directory")
            path = solve_thermoelastic(request, thermal_directory, root, **options)
            value = ThermoelasticReview(path)
            if value.request_sha256 != case_digest(request):
                raise NativeCheckError("Checked thermoelastic run differs from the submitted request.", path)
        elif action in {"thermal-solid", "thermal-bar"}:
            from .thermal_solid_native import solve_thermal_solid
            from .thermal_solid_meshing import run_thermal_bar, validate_thermal_bar_case
            from .thermal_solid_review import ThermalSolidReview
            from .io import case_digest
            from .mystran_native import NativeCheckError

            path = (run_thermal_bar if action == "thermal-bar" else solve_thermal_solid)(request, root, **options)
            value = ThermalSolidReview(path)
            if action == "thermal-bar":
                validate_thermal_bar_case(request, value._case)
            elif value.request_sha256 != case_digest(request):
                raise NativeCheckError("Checked thermal solid differs from the submitted request.", path)
        elif action in {"assembly", "assembly-bar"}:
            from .assemblies import solve_assembly
            from .assembly_meshing import run_bonded_bar, validate_bar_case
            from .assembly_review import AssemblyReview
            from .io import case_digest
            from .mystran_native import NativeCheckError

            path = (run_bonded_bar if action == "assembly-bar" else solve_assembly)(request, root, **options)
            value = AssemblyReview(path)
            if action == "assembly-bar":
                validate_bar_case(request, value._case)
            elif value.request_sha256 != case_digest(request):
                raise NativeCheckError("Checked assembly differs from the submitted request.", path)
        elif action == "nonlinear-study":
            from .nonlinear_studies import run_nonlinear_study
            from .nonlinear_study_archives import read_nonlinear_study
            from .io import case_digest
            from .mystran_native import NativeCheckError

            path, _ = run_nonlinear_study(request, root, **options)
            value = read_nonlinear_study(path)
            if value["report"]["request_sha256"] != case_digest(request):
                raise NativeCheckError("Checked nonlinear study differs from the submitted request.", path)
        elif action == "nonlinear":
            from .solid_nonlinear import solve_nonlinear
            from .nonlinear_review import NonlinearReview

            path = solve_nonlinear(request, root, **options)
            value = NonlinearReview(path)
            from .io import case_digest
            from .mystran_native import NativeCheckError

            if value.request_sha256 != case_digest(request):
                raise NativeCheckError("Checked nonlinear archive differs from the submitted request.", path)
        elif action == "structural-project":
            from .structural_project_runs import run_structural_project, read_structural_project_run
            from .io import case_digest
            from .models import CaseError

            path = run_structural_project(request, root, **options)
            value = read_structural_project_run(path)
            if case_digest(value["project"]) != case_digest(request):
                raise CaseError("Checked structural project differs from the submitted request.")
        elif action == "prestressed-modal":
            from .prestressed_modal import solve_prestressed_modal
            from .prestressed_archives import read_prestressed_run
            from .io import case_digest
            from .models import CaseError

            path = solve_prestressed_modal(request, root, **options)
            value = read_prestressed_run(path)
            if case_digest(value["request"]) != case_digest(request):
                raise CaseError("Checked prestressed run differs from the submitted request.")
        elif action == "modal-study":
            from .modal_studies import run_modal_study
            from .modal_study_archives import read_modal_study
            from .io import case_digest
            from .models import CaseError

            path, _ = run_modal_study(request, root, **options)
            value = read_modal_study(path)
            if value["report"]["request_sha256"] != case_digest(request):
                raise CaseError("Checked modal study differs from the submitted request.")
        elif action == "eigen":
            from .solid_eigen import solve_eigen
            from .eigen_archives import read_eigen_run

            path = solve_eigen(request, root, **options)
            value = read_eigen_run(path)
            from .io import case_digest
            from .models import CaseError

            if case_digest(value["request"]) != case_digest(request):
                raise CaseError("Checked eigenanalysis differs from the submitted request.")
        elif action == "cad-inspect":
            from .cad_import import inspect_cad
            import json

            options = dict(options)
            source = options.pop("cad_file")
            path = inspect_cad(request, source, root, preview=True, **options)
            value = json.loads(read_utf8_text(path / "cad-inspection.json"))
            try:
                from .cad_preview import read_preview
                value["display_triangles"] = read_preview(path, value)
            except Exception as exc:
                value["preview_error"] = str(exc)[:300]
        elif action == "coupling":
            from .coupling import run_coupling_reference

            path, value = run_coupling_reference(request, root, **options)
        elif action == "coupling-runtime":
            from .coupling import probe_coupling_runtime

            value = probe_coupling_runtime(root, **options)
            path = value["probe_directory"]
        elif action == "mesh":
            from .solid_meshing import mesh_solid

            path = mesh_solid(request, root, **options)
            from .mesh_refinement import RefinedBoxGeometry, read_refined_mesh
            if isinstance(request,RefinedBoxGeometry):
                value,_ = read_refined_mesh(path,expected=request)
            else:
                value = SolidMesh.model_validate_json(read_utf8_text(path / "mesh.json"))
        elif action == "study":
            from .solid_studies import run_solid_study

            path, value = run_solid_study(request, root, **options)
            if not value["passed"]:
                raise RuntimeError(f'{value.get("error")} Diagnostics: {path}')
        else:
            from .calculix import solve_solid
            from .solid_archives import read_solid_run

            path = solve_solid(request, root, **options)
            value = read_solid_run(path)
        messages.put((action, path, value, None))
    except Exception as exc:
        messages.put((action, None, None, exc))
