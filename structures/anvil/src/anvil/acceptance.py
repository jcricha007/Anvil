"""One native acceptance batch for the bounded linear preCICE prerequisites."""

from datetime import datetime, timezone
import json, os
from pathlib import Path
from uuid import uuid4
import numpy as np
from .engineering_examples import (
    portal_frame,
    shell_plate,
    rectangle_mesh,
    thermal_plate,
)
from .structural import StructuralCase, StructuralSupport, StructuralLoad
from .engineering_runs import solve_structural, read_engineering_run
from .thermal import ThermalCase, solve_thermal
from .transfer import PressureSurface, transfer_pressure, transfer_temperature
from .beams import BeamCantilever
from .mystran_beams import check_mystran_beam
from .models import SolveError


def simply_supported_shell(n=24):
    mesh = rectangle_mesh(n, n, 1, 1)
    supports = [
        StructuralSupport(node=0, dofs=[1, 2]),
        StructuralSupport(node=n, dofs=[2]),
    ]
    boundary = set(
        sum([mesh.node_regions[k] for k in ["left", "right", "top", "bottom"]], [])
    )
    supports += [StructuralSupport(node=i, dofs=[3]) for i in boundary]
    p = np.array(mesh.nodes)
    loads = np.zeros(len(p))
    for tri in mesh.triangles:
        xyz = p[list(tri)]
        a, b = xyz[1] - xyz[0], xyz[2] - xyz[0]
        area = (a[0] * b[1] - a[1] * b[0]) / 2
        x, y = xyz.mean(axis=0)
        pressure = 100 * np.sin(np.pi * x) * np.sin(np.pi * y)
        for i in tri:
            loads[i] -= pressure * area / 3
    return StructuralCase(
        name="Navier simply supported square sine pressure",
        kind="flat_shell",
        nodes=mesh.nodes,
        triangles=mesh.triangles,
        thickness_m=0.01,
        supports=supports,
        loads=[
            StructuralLoad(node=i, force_n=(0, 0, v)) for i, v in enumerate(loads) if v
        ],
    )


def run_acceptance(root="runs", *, mystran=None, elmer=None, require_native=False):
    folder = (
        Path(root).resolve()
        / f'acceptance-{datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")}-{uuid4().hex[:8]}'
    )
    folder.mkdir(parents=True, exist_ok=False)
    rows = []
    mystran = mystran or os.environ.get("ANVIL_MYSTRAN_EXECUTABLE")
    elmer = elmer or os.environ.get("ANVIL_ELMER_EXECUTABLE")
    thermal_folder = None

    def run(name, operation):
        try:
            detail = operation()
            rows.append({"name": name, "status": "passed", "detail": detail})
        except Exception as exc:
            rows.append({"name": name, "status": "failed", "error": str(exc)})

    def pressure_check():
        c = shell_plate(2, 2, 0)
        s = PressureSurface(
            points_m=[(0, 0, 0), (1, 0, 0), (0, 0.5, 0)],
            triangles=[(0, 1, 2)],
            pressure_pa=[100],
        )
        _, audit = transfer_pressure(s, c)
        return audit

    run("pressure_force_moment_conservation", pressure_check)
    if mystran:
        for name, b in [
            ("beam_axial_bending", BeamCantilever(axial_force_n=700, end_moment_nm=12)),
            (
                "beam_shear_rotated",
                BeamCantilever(
                    angle_deg=37,
                    shear_factor=5 / 6,
                    axial_force_n=700,
                    end_moment_nm=12,
                ),
            ),
        ]:

            def beam_check(b=b):
                checked = check_mystran_beam(
                    b, folder, executable=mystran, include_elements=True
                )
                if not checked.report["passed"]:
                    raise SolveError(
                        "Beam reference/section comparison failed: "
                        + str(checked.directory)
                    )
                return {
                    "directory": str(checked.directory),
                    "checks": checked.report["checks"],
                    "element_checks": checked.report["element_checks"],
                }

            run(name, beam_check)

        def frame_check():
            checked = solve_structural(portal_frame(), folder, executable=mystran)
            return {
                "directory": str(checked),
                "checks": read_engineering_run(checked)["result"]["checks"],
            }

        run("general_portal_frame", frame_check)

        def pressure_solve():
            c = shell_plate(8, 4, 0)
            surface = PressureSurface(
                points_m=[(*p, 0) for p in c.nodes],
                triangles=c.triangles,
                pressure_pa=[100] * len(c.triangles),
            )
            loaded, audit = transfer_pressure(surface, c)
            checked = solve_structural(
                loaded, folder, executable=mystran, transfer_audit=audit
            )
            return {
                "directory": str(checked),
                "transfer": audit,
                "checks": read_engineering_run(checked)["result"]["checks"],
            }

        run("pressure_to_native_shell", pressure_solve)

        def shell_check():
            c = simply_supported_shell()
            checked = solve_structural(c, folder, executable=mystran)
            result = read_engineering_run(checked)["result"]
            centre = 12 * 25 + 12
            D = (
                c.material.young_modulus_pa
                * c.thickness_m**3
                / (12 * (1 - c.material.poisson_ratio**2))
            )
            expected = -100 / (D * np.pi**4 * 4)
            actual = result["displacement_6dof"][centre][2]
            error = abs(actual / expected - 1)
            if error > 0.05:
                raise SolveError(
                    f"Shell Navier benchmark error {error:.3%} exceeds 5%; diagnostics: {checked}"
                )
            return {
                "directory": str(checked),
                "centre_displacement_m": actual,
                "kirchhoff_navier_reference_m": expected,
                "relative_error": error,
                "reference_tolerance": 0.05,
            }

        run("shell_navier_bending", shell_check)
    else:
        rows.append(
            {
                "name": "mystran_native_benchmarks",
                "status": "not_run",
                "reason": "Set ANVIL_MYSTRAN_EXECUTABLE to MYSTRAN 19.0.0.",
            }
        )
    if elmer:

        def conduction():
            nonlocal thermal_folder
            c = thermal_plate()
            thermal_folder = solve_thermal(c, folder, executable=elmer)
            r = read_engineering_run(thermal_folder)["result"]
            expected = 293.15 + 50 * np.array(c.mesh.nodes)[:, 0]
            error = float(np.max(np.abs(np.array(r["temperature_k"]) - expected))) / 50
            if error > 1e-6:
                raise SolveError(
                    "Native conduction differs from the Fourier linear-temperature benchmark."
                )
            return {"directory": str(thermal_folder), "temperature_relative": error}

        run("elmer_fourier_conduction", conduction)
        for restrained in [False, True]:

            def expansion(restrained=restrained):
                c = thermal_plate(8, 4, True)
                d = c.model_dump()
                for bc in d["temperatures"]:
                    bc["temperature_k"] = 343.15
                if restrained:
                    d["supports"] = [
                        {"node": i, "dofs": [1, 2]} for i in range(len(c.mesh.nodes))
                    ]
                c = ThermalCase.model_validate(d)
                checked = solve_thermal(c, folder, executable=elmer)
                r = read_engineering_run(checked)["result"]
                sigma = np.array(r["element_stress_pa"])
                if restrained:
                    expected = (
                        -c.material.young_modulus_pa
                        * c.expansion_per_k
                        * 50
                        / (1 - c.material.poisson_ratio)
                    )
                    error = float(
                        np.max(np.abs(sigma - np.array([expected, expected, 0])))
                    ) / abs(expected)
                else:
                    expected = c.expansion_per_k * 50 * np.array(c.mesh.nodes)
                    error = float(
                        np.max(np.abs(np.array(r["displacement_m"]) - expected))
                    ) / float(np.max(expected))
                if error > 1e-5:
                    raise SolveError(
                        "Native thermal expansion differs from the exact uniform-temperature reference."
                    )
                return {"directory": str(checked), "reference_relative": error}

            run(
                "elmer_restrained_expansion" if restrained else "elmer_free_expansion",
                expansion,
            )
        if mystran and thermal_folder:

            def sequential():
                from .structural import FrameMember

                c = StructuralCase(
                    nodes=[(0, 0), (0.5, 0), (1, 0)],
                    members=[FrameMember(nodes=(0, 1)), FrameMember(nodes=(1, 2))],
                    supports=[StructuralSupport(node=0, dofs=[1, 2, 6])],
                )
                c, audit = transfer_temperature(thermal_folder, c)
                checked = solve_structural(
                    c, folder, executable=mystran, transfer_audit=audit
                )
                return {"directory": str(checked), "transfer": audit}

            run("elmer_temperature_to_mystran_frame", sequential)
    else:
        rows.append(
            {
                "name": "elmer_native_benchmarks",
                "status": "not_run",
                "reason": "Set ANVIL_ELMER_EXECUTABLE to ElmerSolver 26.2.",
            }
        )
    failed = any(r["status"] == "failed" for r in rows)
    missing = any(r["status"] == "not_run" for r in rows)
    complete = not failed and not missing
    report = {
        "schema_version": "1.0",
        "kind": "precice_prerequisite_acceptance",
        "status": "failed" if failed else "incomplete" if missing else "passed",
        "passed": not failed and (not require_native or not missing),
        "full_native_acceptance": complete,
        "preCICE_integrated": False,
        "checks": rows,
    }
    (folder / "acceptance.json").write_text(
        json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )
    return folder, report
