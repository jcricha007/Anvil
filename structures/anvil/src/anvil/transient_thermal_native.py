"""Elmer 26.2 BDF1 conduction, complete timestamp binding and retained evidence."""

import json
import re
from pathlib import Path
import xml.etree.ElementTree as ET
import numpy as np
from .transient_thermal import TransientThermalCase, history_field, transient_result
from .thermal_solid_native import (
    thermal_mesh_files,
    elmer_executable,
    elmer_environment,
    read_solid_temperature,
    check_thermal_log,
)
from .thermal import ELMER_VERSION, ELMER_SOURCE_COMMIT
from .models import SolveError
from .io import case_digest
from .engineering_runs import new_run, seal_run
from .native_workspace import native_workspace
from .beam_archives import _bytes
from . import mystran_native as native


def time_table(key, times, values):
    return (
        f"  {key} = Variable Time\n    Real\n"
        + "".join(f"      {t:.17g} {v:.17g}\n" for t, v in zip(times, values))
        + "    End\n"
    )


def transient_input_files(request):
    c = TransientThermalCase.validated(request)
    files = thermal_mesh_files(c.instant(0))
    count = len(c.time_points_s) - 1
    sizes = " ".join(f"{v:.17g}" for v in np.diff(c.time_points_s))
    ones = " ".join(["1"] * count)
    text = f"""Header
  CHECK KEYWORDS Warn
  Mesh DB "." "mesh"
End
Simulation
  Coordinate System = Cartesian 3D
  Simulation Type = Transient
  Timestepping Method = BDF
  BDF Order = 1
  Timestep Intervals({count}) = {ones}
  Timestep Sizes({count}) = {sizes}
  Output Intervals({count}) = {ones}
End
Equation 1
  Active Solvers(2) = 1 2
End
Initial Condition 1
  Temperature = Real {c.initial_temperature_k:.17g}
End
Solver 1
  Equation = "Heat Equation"
  Procedure = "HeatSolveVec" "HeatSolver"
  Variable = "Temperature"
  Variable DOFs = 1
  Element Integration Points = String "-tetra 64"
  Stabilize = Logical False
  Bubbles = Logical False
  Lumped Mass Matrix = Logical False
  Linear System Solver = Iterative
  Linear System Iterative Method = BiCGStab
  Linear System Preconditioning = ILU0
  Linear System Max Iterations = 10000
  Linear System Convergence Tolerance = 1.0e-12
  Linear System Abort Not Converged = Logical True
  Nonlinear System Max Iterations = 1
End
Solver 2
  Equation = ResultOutput
  Exec Solver = After Timestep
  Procedure = "ResultOutputSolve" "ResultOutputSolver"
  Output File Name = "solution"
  Vtu Format = Logical True
  Vtu Time Collection = Logical True
  Binary Output = Logical True
  Single Precision = Logical False
  Save Bulk Only = Logical True
  Scalar Field 1 = "Temperature"
End
"""
    for i, b in enumerate(c.bodies, 1):
        text += f"""Body {i}
  Target Bodies(1) = {i}
  Equation = 1
  Material = {i}
  Body Force = {i}
  Initial Condition = 1
End
Material {i}
  Density = Real {b.density_kg_m3:.17g}
  Heat Capacity = Real {b.specific_heat_j_kgk:.17g}
  Heat Conductivity = Real {b.conductivity_w_mk:.17g}
End
Body Force {i}
"""
        text += (
            time_table("Volumetric Heat Source", c.time_points_s, b.heat_source_w_m3)
            + "End\n"
        )
    for i, b in enumerate(c.boundaries, 1):
        text += f"Boundary Condition {i}\n  Target Boundaries(1) = {i}\n"
        key = {
            "temperature": "Temperature",
            "heat_flux": "Heat Flux",
            "convection": "External Temperature",
        }[b.kind]
        if b.kind != "temperature":
            text += "  Heat Flux BC = Logical True\n"
        if b.kind == "convection":
            text += f"  Heat Transfer Coefficient = Real {b.coefficient_w_m2k:.17g}\n"
        text += time_table(key, c.time_points_s, getattr(b, history_field(b))) + "End\n"
    files["case.sif"] = text
    return files


def read_transient_outputs(work, case):
    """PVD establishes times and order; each VTU independently binds full topology."""
    work = Path(work)
    pvd = list(work.rglob("*.pvd"))
    if len(pvd) != 1:
        raise SolveError("Expected one native transient thermal time collection.")
    raw = _bytes(pvd[0], 128 * 1024)
    if b"<!DOCTYPE" in raw.upper():
        raise SolveError("Unsafe thermal time collection XML.")
    try:
        tree = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise SolveError("Invalid thermal time collection.") from exc
    if tree.tag != "VTKFile" or tree.get("type") != "Collection":
        raise SolveError("Expected a VTK time collection.")
    entries = tree.findall("./Collection/DataSet")
    if len(entries) != len(case.time_points_s) - 1:
        raise SolveError("Missing or extra native transient timesteps.")
    paths, temperatures = [], []
    for i, entry in enumerate(entries, 1):
        time = float(entry.get("timestep", "nan"))
        target = case.time_points_s[i]
        if not np.isfinite(time) or abs(time - target) > 1e-12 * max(target, 1e-8):
            raise SolveError(
                "Native transient timestamp differs from the prescribed history."
            )
        name = entry.get("file", "")
        if (
            not re.fullmatch(r"solution_t[0-9]{4}\.vtu", name)
            or entry.get("part", "0") != "0"
        ):
            raise SolveError("Unsafe or unsupported transient output path/part.")
        path = pvd[0].parent / name
        paths.append(path)
        temperatures.append(read_solid_temperature(path, case.mesh)["temperature_k"])
    if len(set(paths)) != len(paths) or set(paths) != set(work.rglob("*.vtu")):
        raise SolveError(
            "Transient VTU inventory has duplicated or unaccounted timesteps."
        )
    return paths, temperatures


def solve_transient_thermal(
    request, root="runs", *, executable=None, cancel_event=None
):
    from . import __version__

    c = TransientThermalCase.validated(request)
    binary = elmer_executable(executable)
    folder = new_run(c, root, "transient-thermal")
    work = folder / "native"
    work.mkdir()
    report = dict(
        schema_version="1.0",
        kind="transient_thermal_run",
        backend="elmer",
        backend_version=ELMER_VERSION,
        source_commit=ELMER_SOURCE_COMMIT,
        application_version=__version__,
        request_sha256=case_digest(c),
        executable_sha256=native._hash(binary),
        timeout_s=c.timeout_s,
        native_solver_executed=False,
        native_solver_completed=False,
        passed=False,
        status="failed",
    )
    try:
        with native_workspace(
            work,
            report,
            root_env="ANVIL_ELMER_WORK_ROOT",
            directory_name="anvil-elmer",
            recursive=True,
        ) as execution:
            for name, content in transient_input_files(c).items():
                path = execution / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content.encode("ascii"))
            native._execute(
                [str(binary), "--version"],
                execution,
                min(c.timeout_s, 10),
                "version",
                solver_name="ElmerSolver",
                cancel_event=cancel_event,
                env_overrides=elmer_environment(binary),
            )
            if not re.search(
                r"Version:\s*26\.2(?:\D|$)",
                native._text(execution / "version.stdout.log"),
                re.I,
            ):
                raise SolveError("Transient thermal adapter requires ElmerSolver 26.2.")
            native._execute(
                [str(binary), "case.sif"],
                execution,
                c.timeout_s,
                "solve",
                solver_name="ElmerSolver",
                cancel_event=cancel_event,
                on_start=lambda: report.update(native_solver_executed=True),
                env_overrides=elmer_environment(binary),
            )
            check_thermal_log(
                native._text(execution / "solve.stdout.log")
                + native._text(execution / "solve.stderr.log")
            )
            if native._hash(binary) != report["executable_sha256"]:
                raise SolveError("Elmer executable changed during the solve.")
        if cancel_event is not None and cancel_event.is_set():
            raise SolveError("Transient thermal run cancelled.")
        paths, temperatures = read_transient_outputs(work, c)
        report["native_solver_completed"] = True
        result = transient_result(c, temperatures)
        (folder / "result.json").write_text(
            json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8"
        )
        sizes = [p.stat().st_size for p in folder.rglob("*") if p.is_file()]
        if (
            len(sizes) > 256
            or max(sizes) > native.MAX_FILE_BYTES
            or sum(sizes) > native.MAX_WORK_BYTES
        ):
            raise SolveError("Transient thermal archive exceeds the output budget.")
        report.update(
            passed=result["passed"],
            status="heat_checks_passed" if result["passed"] else "heat_checks_failed",
            temperature_files=[p.relative_to(folder).as_posix() for p in paths],
            step_checks=[
                dict(
                    step=r["step"],
                    time_s=r["time_s"],
                    checks=r["checks"],
                    check_limits=r["check_limits"],
                )
                for r in result["steps"]
            ],
        )
        if not result["passed"]:
            raise SolveError(
                "Native transient temperatures failed independent heat-storage/balance checks."
            )
        return folder
    except Exception as exc:
        report["error"] = str(exc)
        if cancel_event is not None and cancel_event.is_set():
            report["status"] = "cancelled"
        raise native.NativeCheckError(str(exc), folder) from exc
    finally:
        seal_run(folder, report)


def export_transient_input(request, root="runs"):
    c = TransientThermalCase.validated(request)
    folder = new_run(c, root, "transient-thermal-input")
    for name, content in transient_input_files(c).items():
        path = folder / "native" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode("ascii"))
    seal_run(
        folder,
        dict(
            kind="transient_thermal_input",
            request_sha256=case_digest(c),
            status="export_only",
            passed=False,
            native_solver_executed=False,
        ),
    )
    return folder
