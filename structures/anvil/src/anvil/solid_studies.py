"""Native 3D displacement mesh studies and traditional FEM acceptance benchmarks."""

import json
from pathlib import Path
import numpy as np
from .solids import (
    SolidGeometry,
    SolidMesh,
    solid_preset,
    applied_forces,
    SolidSurfaceLoad,
)
from .solid_meshing import mesh_solid
from .calculix import solve_solid
from .solid_archives import read_solid_run
from .engineering_runs import new_run, seal_run
from .models import CaseError


def end_displacement(case, result, mode):
    # Work-conjugate average displacement on the loaded end (quadratic weights).
    loads = applied_forces(case)
    axis = 0 if mode == "tension" else 2
    total = float(loads[:, axis].sum())
    if total == 0:
        raise CaseError("The selected study requires a nonzero end resultant.")
    return float(loads[:, axis] @ np.asarray(result["displacement_m"])[:, axis] / total)


def run_solid_study(
    geometry,
    output="runs",
    *,
    mode="cantilever",
    force_n=-100.0,
    levels=3,
    ratio=1.5,
    tolerance_relative=0.02,
    step_file=None,
    cad_file=None,
    body_index=None,
    heal=False,
    expected_cad_sha256=None,
    executable=None,
    timeout_s=120
):
    geometry = SolidGeometry.model_validate(geometry)
    if (
        mode not in {"tension", "cantilever"}
        or type(levels) != int
        or not 3 <= levels <= 5
        or not 1.1 <= ratio <= 2
        or not 0 < tolerance_relative < 1
    ):
        raise CaseError(
            "Study requires 3..5 levels, refinement ratio 1.1..2 and a relative tolerance in (0,1)."
        )
    folder = new_run(geometry, output, "solid-study")
    report = {
        "schema_version": "1.0",
        "kind": "solid_study",
        "passed": False,
        "mode": mode,
        "force_n": force_n,
        "ratio": ratio,
        "tolerance_relative": tolerance_relative,
        "levels": [],
        "stop_reason": "failed",
        "warnings": [
            "Mesh change is not an error bound. Displacement convergence does not certify stress.",
            "Geometry, material, total end force and boundary definitions are preserved.",
        ],
    }
    try:
        previous = None
        for level in range(levels):
            request = geometry.model_copy(
                update={"mesh_size_m": geometry.mesh_size_m / ratio**level}
            )
            meshfolder = mesh_solid(
                request,
                folder / "meshes",
                step_file=step_file,
                cad_file=cad_file,
                body_index=body_index,
                heal=heal,
                expected_cad_sha256=expected_cad_sha256,
                timeout_s=timeout_s,
            )
            mesh = SolidMesh.model_validate_json(
                (meshfolder / "mesh.json").read_text(encoding="utf-8")
            )
            case = solid_preset(mesh, mode, force_n)
            run = solve_solid(
                case, folder / "levels", executable=executable, timeout_s=timeout_s
            )
            loaded = read_solid_run(run)
            displacement = end_displacement(case, loaded["result"], mode)
            change = (
                None
                if previous is None
                else abs(displacement - previous) / max(abs(displacement), 1e-300)
            )
            report["levels"].append(
                {
                    "level": level + 1,
                    "mesh_size_m": request.mesh_size_m,
                    "nodes": len(mesh.nodes),
                    "elements": len(mesh.tetrahedra),
                    "run_directory": run.relative_to(folder).as_posix(),
                    "end_displacement_m": displacement,
                    "change_relative": change,
                }
            )
            previous = displacement
            if level >= 2 and change <= tolerance_relative:
                report["stop_reason"] = "tolerance_met"
                break
        else:
            report["stop_reason"] = "maximum_levels"
        report["passed"] = True
    except Exception as exc:
        report["error"] = str(exc)
    finally:
        seal_run(folder, report)
    return folder, report


def solid_acceptance(output="runs", *, executable=None, require_native=False):
    from .calculix import calculix_executable

    geometry = SolidGeometry(
        length_m=0.3, width_m=0.05, height_m=0.05, mesh_size_m=0.025
    )
    folder = new_run(geometry, output, "solid-acceptance")
    report = {
        "schema_version": "1.0",
        "kind": "solid_acceptance",
        "passed": False,
        "full_native_acceptance": False,
        "checks": [],
    }
    try:
        binary = calculix_executable(executable)
    except (CaseError, OSError) as exc:
        report.update(
            status="failed" if require_native else "native_unavailable", error=str(exc)
        )
        seal_run(folder, report)
        return folder, report
    try:
        meshes = mesh_solid(geometry, folder / "meshes")
        mesh = SolidMesh.model_validate_json(
            (meshes / "mesh.json").read_text(encoding="utf-8")
        )
        for mode in ["tension", "pressure"]:
            case = solid_preset(mesh, "tension", 1000.0)
            if mode == "pressure":
                case.surface_loads = [
                    SolidSurfaceLoad(region="xmax", pressure_pa=400000.0)
                ]
            run = solve_solid(case, folder / "runs", executable=binary)
            loaded = read_solid_run(run)
            expected = (
                (1000.0 if mode == "tension" else -1000.0) * 0.3 / (70e9 * 0.05**2)
            )
            actual = end_displacement(case, loaded["result"], "tension")
            error = abs(actual - expected) / abs(expected)
            stress = np.asarray(loaded["result"]["ip_stress_pa"])
            stress_expected = (1000.0 if mode == "tension" else -1000.0) / 0.05**2
            stress_error = float(
                np.abs(stress[:, :, 0] - stress_expected).max() / abs(stress_expected)
            )
            passed = error <= 2e-4 and stress_error <= 2e-4
            report["checks"].append(
                {
                    "name": "solid_" + mode + "_EA",
                    "status": "passed" if passed else "failed",
                    "displacement_relative": error,
                    "stress_relative": stress_error,
                    "run_directory": run.relative_to(folder).as_posix(),
                }
            )
        study, info = run_solid_study(
            geometry,
            folder / "studies",
            executable=binary,
            levels=3,
            ratio=1.4,
            tolerance_relative=0.02,
        )
        if not info["passed"]:
            raise CaseError(
                "Native cantilever study failed: "
                + info.get("error", "unknown failure")
            )
        # End force is a uniform traction: Euler-Bernoulli plus Timoshenko shear reference.
        E = 70e9
        nu = 0.3
        L = 0.3
        area = 0.05**2
        I = 0.05 * 0.05**3 / 12
        G = E / (2 * (1 + nu))
        force = -100.0
        expected = force * L**3 / (3 * E * I) + force * L / ((5 / 6) * G * area)
        actual = info["levels"][-1]["end_displacement_m"]
        error = abs(actual - expected) / abs(expected)
        passed = error <= 0.05 and info["stop_reason"] == "tolerance_met"
        report["checks"].append(
            {
                "name": "solid_cantilever_bending_shear_and_refinement",
                "status": "passed" if passed else "failed",
                "beam_reference_relative": error,
                "last_mesh_change_relative": info["levels"][-1]["change_relative"],
                "study_directory": study.relative_to(folder).as_posix(),
            }
        )
        report["passed"] = all(c["status"] == "passed" for c in report["checks"])
        report["full_native_acceptance"] = report["passed"]
        report["status"] = "passed" if report["passed"] else "failed"
    except Exception as exc:
        report.update(status="failed", error=str(exc))
    finally:
        seal_run(folder, report)
    return folder, report
