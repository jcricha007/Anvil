"""Fresh native axial-load references with an independent beam characteristic."""

import json
import math
import numpy as np
from .models import Material
from .solids import SolidGeometry, SolidMesh, SolidCase, SolidSupport, SolidSurfaceLoad
from .solid_meshing import mesh_solid
from .solid_eigen import SolidEigenRequest, solve_eigen
from .solid_nonlinear import SolidNonlinearRequest
from .prestressed_modal import (
    PrestressedModalRequest,
    solve_prestressed_modal,
    request_from_preload,
)
from .prestressed_archives import read_prestressed_run
from .eigen_archives import read_eigen_run
from .calculix import calculix_executable
from .engineering_runs import new_run
from .mystran_native import NativeCheckError


def cantilever_frequency(young, density, length, area, inertia, axial_force):
    """First root of EI w'''' - N w'' = rho A omega² w (tension N > 0).

    Clamp: w=w'=0. Free end: w''=0, EI w'''-N w'=0.
    This scalar characteristic is an analytical beam limit, not a solid FE solve.
    """
    from scipy.optimize import brentq

    p = axial_force * length**2 / (young * inertia)
    if p <= -(math.pi**2) / 4:
        raise ValueError(
            "Beam reference must remain below the first compressive buckling load."
        )

    def characteristic(q):
        root = math.sqrt(p * p + 4 * q * q)
        a, b = math.sqrt((root + p) / 2), math.sqrt((root - p) / 2)
        return (
            2 * a * a * b * b
            + (a**4 + b**4) * math.cosh(a) * math.cos(b)
            + a * b * p * math.sinh(a) * math.sin(b)
        )

    previous = 1e-5
    for current in np.linspace(0.025, 30, 1200):
        if characteristic(previous) * characteristic(current) < 0:
            q = brentq(characteristic, previous, current, xtol=1e-12)
            return (
                q
                * math.sqrt(young * inertia / (density * area))
                / (2 * math.pi * length**2)
            )
        previous = current
    raise ValueError("No first beam root bracketed in the qualified range.")


def prestressed_acceptance(root="runs", *, executable=None):
    geometry = SolidGeometry(
        length_m=0.5, width_m=0.03, height_m=0.02, mesh_size_m=0.05
    )
    folder = new_run(geometry, root, "prestressed-acceptance")
    report = dict(
        kind="prestressed_modal_acceptance", status="failed", passed=False, runs=[]
    )
    try:
        try:
            binary = calculix_executable(executable)
        except (ValueError, OSError) as exc:
            report.update(status="native_unavailable", error=str(exc))
            return folder, report
        young, rho = 70e9, 2700.0
        length, width, height = geometry.length_m, geometry.width_m, geometry.height_m
        area = width * height
        inertias = [width * height**3 / 12, height * width**3 / 12]
        references = {
            label: [
                cantilever_frequency(young, rho, length, area, i, force)
                for i in inertias
            ]
            for label, force in (("tension", 4000), ("compression", -4000))
        }
        cases, results = [], {}
        for level, size in enumerate((0.05, 0.02551), 1):
            meshdir = mesh_solid(
                geometry.model_copy(update=dict(mesh_size_m=size)), folder / "meshes"
            )
            mesh = SolidMesh.model_validate_json(
                (meshdir / "mesh.json").read_text(encoding="utf-8")
            )
            case = SolidCase(
                mesh=mesh,
                material=Material(young_modulus_pa=young, poisson_ratio=0.3),
                supports=[SolidSupport(node=i) for i in mesh.region_nodes("xmin")],
            )
            cases.append(case)
            for label, force in (("tension", 4000), ("compression", -4000)):
                data = case.model_dump()
                data["surface_loads"] = [
                    SolidSurfaceLoad(
                        region="xmax", total_force_n=(force, 0, 0)
                    ).model_dump()
                ]
                preload = SolidNonlinearRequest(
                    case=SolidCase.model_validate(data),
                    initial_increment=0.5,
                    maximum_increment=0.5,
                )
                request = PrestressedModalRequest(
                    preload=preload, density_kg_m3=rho, modes=4
                )
                path = solve_prestressed_modal(
                    request, folder / "runs", executable=binary
                )
                loaded = read_prestressed_run(path)
                results[label, level] = loaded
                report["runs"].append(
                    dict(
                        label=label,
                        level=level,
                        directory=str(path),
                        elements=len(mesh.tetrahedra),
                        frequencies_hz=[
                            m["frequency_hz"] for m in loaded["result"]["modes"]
                        ],
                    )
                )
        unloaded = solve_eigen(
            SolidEigenRequest(case=cases[-1], density_kg_m3=rho, modes=4),
            folder / "unloaded",
            executable=binary,
        )
        base = read_eigen_run(unloaded)
        near = results["tension", 2]["request"].model_dump()
        near["preload"]["case"]["surface_loads"][0]["total_force_n"] = [0.04, 0, 0]
        path = solve_prestressed_modal(
            PrestressedModalRequest.model_validate(near),
            folder / "near-zero",
            executable=binary,
        )
        near_loaded = read_prestressed_run(path)
        report["unloaded_directory"] = str(unloaded)
        report["near_zero_directory"] = str(path)
        source = results["tension", 2]["preload"]["directory"]
        dense = request_from_preload(source, density_kg_m3=4 * rho, modes=4)
        path = solve_prestressed_modal(
            dense, folder / "density", executable=binary, preload_directory=source
        )
        dense_loaded = read_prestressed_run(path)
        report["density_directory"] = str(path)
        # An equilibrium may exist on an unstable straight branch. Reject its tangent.
        unstable = results["compression", 1]["request"].model_dump()
        unstable["preload"]["case"]["surface_loads"][0]["total_force_n"] = [
            -1.2 * math.pi**2 * young * inertias[0] / (4 * length**2),
            0,
            0,
        ]
        rejected = False
        try:
            solve_prestressed_modal(
                PrestressedModalRequest.model_validate(unstable),
                folder / "unstable",
                executable=binary,
            )
        except NativeCheckError as exc:
            report["unstable_diagnostic"] = str(exc)
            report["unstable_directory"] = str(exc.directory)
            rejected = "tangent" in str(exc) and (
                "positive definite" in str(exc) or "singular" in str(exc)
            )
        frequencies = lambda v: np.array(
            [m["frequency_hz"] for m in v["result"]["modes"]]
        )
        nominal = frequencies(base)
        errors = {
            label: float(np.max(np.abs(frequencies(results[label, 2])[:2] / ref - 1)))
            for label, ref in references.items()
        }
        mass = np.array(
            [
                m["effective_mass_kg"]
                for m in results["tension", 2]["participation"]["modes"]
            ]
        )
        dense_mass = np.array(
            [m["effective_mass_kg"] for m in dense_loaded["participation"]["modes"]]
        )
        checks = dict(
            beam_reference_relative=max(errors.values()),
            last_mesh_change_relative=max(
                float(
                    np.max(
                        np.abs(
                            frequencies(results[label, 2])[:2]
                            / frequencies(results[label, 1])[:2]
                            - 1
                        )
                    )
                )
                for label in references
            ),
            near_zero_relative=float(
                np.max(np.abs(frequencies(near_loaded) / nominal - 1))
            ),
            density_frequency_relative=float(
                np.max(
                    np.abs(
                        2
                        * frequencies(dense_loaded)
                        / frequencies(results["tension", 2])
                        - 1
                    )
                )
            ),
            density_mass_relative=float(np.max(np.abs(dense_mass / 4 - mass)))
            / base["result"]["mass_kg"],
            tension_stiffens=bool(
                np.all(frequencies(results["tension", 2])[:2] > nominal[:2])
            ),
            compression_softens=bool(
                np.all(frequencies(results["compression", 2])[:2] < nominal[:2])
            ),
            refinement_increases_elements=len(cases[-1].mesh.tetrahedra)
            > len(cases[0].mesh.tetrahedra),
            unstable_tangent_rejected=rejected,
        )
        passed = (
            checks["beam_reference_relative"] < 0.03
            and checks["last_mesh_change_relative"] < 0.02
            and checks["near_zero_relative"] < 2e-5
            and checks["density_frequency_relative"] < 2e-5
            and checks["density_mass_relative"] < 2e-5
            and all(
                checks[k]
                for k in (
                    "tension_stiffens",
                    "compression_softens",
                    "refinement_increases_elements",
                    "unstable_tangent_rejected",
                )
            )
        )
        report.update(
            passed=passed,
            status="benchmarks_passed" if passed else "benchmarks_failed",
            checks=checks,
            reference_frequency_hz=references,
            beam_reference_errors=errors,
            launch_directory=str(results["tension", 2]["directory"]),
        )
        return folder, report
    except Exception as exc:
        report["error"] = str(exc)
        raise
    finally:
        (folder / "acceptance.json").write_text(
            json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8"
        )
