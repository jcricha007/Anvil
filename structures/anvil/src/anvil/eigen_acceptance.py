"""Native solid eigenanalysis against beam limits, refinement and scaling."""

import json
import math
import numpy as np
from .solids import SolidGeometry, SolidMesh, SolidCase, SolidSupport, SolidSurfaceLoad
from .solid_eigen import SolidEigenRequest, solve_eigen
from .eigen_archives import read_eigen_run
from .solid_meshing import mesh_solid
from .engineering_runs import new_run, seal_run
from .calculix import calculix_executable


def eigen_acceptance(root="runs", *, executable=None, require_native=False):
    geometry = SolidGeometry(
        length_m=0.5, width_m=0.03, height_m=0.02, mesh_size_m=0.05
    )
    folder = new_run(geometry, root, "eigen-acceptance")
    report = dict(kind="eigen_acceptance", passed=False, status="failed", levels=[])
    try:
        try:
            binary = calculix_executable(executable)
        except (ValueError, OSError) as exc:
            report.update(status="native_unavailable", error=str(exc))
            return folder, report
        e, rho, length, width, height, force = 70e9, 2700.0, 0.5, 0.03, 0.02, 1000.0
        inertias = np.array([width * height**3 / 12, height * width**3 / 12])
        frequency = (
            1.875104068711961**2
            / (2 * np.pi * length**2)
            * np.sqrt(e * inertias / (rho * width * height))
        )
        factors = np.pi**2 * e * inertias / (4 * length**2 * force)
        macs = []
        for size in [0.05, 0.035, 0.025]:
            g = geometry.model_copy(update=dict(mesh_size_m=size))
            meshdir = mesh_solid(g, folder / "meshes")
            mesh = SolidMesh.model_validate_json(
                (meshdir / "mesh.json").read_text(encoding="utf-8")
            )
            c = SolidCase(
                mesh=mesh,
                supports=[
                    SolidSupport(node=i, dofs=[1, 2, 3])
                    for i in mesh.region_nodes("xmin")
                ],
            )
            modal = SolidEigenRequest(case=c, modes=4, density_kg_m3=rho)
            mp = solve_eigen(modal, folder / "levels", executable=binary)
            mr = read_eigen_run(mp)["result"]
            c = SolidCase.model_validate(c.model_dump())
            c.surface_loads = [
                SolidSurfaceLoad(region="xmax", total_force_n=(-force, 0, 0))
            ]
            buckle = SolidEigenRequest(case=c, modes=4, analysis="buckling")
            bp = solve_eigen(buckle, folder / "levels", executable=binary)
            br = read_eigen_run(bp)["result"]
            freq = [v["frequency_hz"] for v in mr["modes"][:2]]
            fac = [v["buckling_factor"] for v in br["modes"][:2]]
            x = np.asarray(mesh.nodes)[:, 0] / length
            beta = 1.875104068711961
            shape = (
                np.cosh(beta * x)
                - np.cos(beta * x)
                - (np.cosh(beta) + np.cos(beta))
                / (np.sinh(beta) + np.sin(beta))
                * (np.sinh(beta * x) - np.sin(beta * x))
            )
            bshape = 1 - np.cos(np.pi * x / 2)
            for result, ref in [(mr, shape), (br, bshape)]:
                for m, axis in zip(result["modes"][:2], [2, 1]):
                    v = np.asarray(m["shape_unit_peak"])[:, axis]
                    macs.append(float((v @ ref) ** 2 / ((v @ v) * (ref @ ref))))
            report["levels"].append(
                dict(
                    mesh_size_m=size,
                    nodes=len(mesh.nodes),
                    elements=len(mesh.tetrahedra),
                    frequency_hz=freq,
                    buckling_factor=fac,
                    modal_directory=mp.relative_to(folder).as_posix(),
                    buckling_directory=bp.relative_to(folder).as_posix(),
                )
            )
        dense = modal.model_copy(deep=True)
        dense.density_kg_m3 = 4 * rho
        dp = solve_eigen(dense, folder / "scaling", executable=binary)
        df = np.array(
            [v["frequency_hz"] for v in read_eigen_run(dp)["result"]["modes"][:2]]
        )
        doubled = buckle.model_copy(deep=True)
        doubled.case.surface_loads = [
            SolidSurfaceLoad(region="xmax", total_force_n=(-2 * force, 0, 0))
        ]
        lp = solve_eigen(doubled, folder / "scaling", executable=binary)
        lf = np.array(
            [v["buckling_factor"] for v in read_eigen_run(lp)["result"]["modes"][:2]]
        )
        current = report["levels"][-1]
        previous = report["levels"][-2]
        checks = dict(
            frequency_reference_relative=float(
                np.max(np.abs(np.array(current["frequency_hz"]) / frequency - 1))
            ),
            buckling_reference_relative=float(
                np.max(np.abs(np.array(current["buckling_factor"]) / factors - 1))
            ),
            last_mesh_change_relative=float(
                max(
                    np.max(np.abs(np.array(current[k]) / previous[k] - 1))
                    for k in ["frequency_hz", "buckling_factor"]
                )
            ),
            minimum_shape_mac=min(macs),
            density_scaling_relative=float(
                np.max(np.abs(2 * df / current["frequency_hz"] - 1))
            ),
            load_scaling_relative=float(
                np.max(np.abs(2 * lf / current["buckling_factor"] - 1))
            ),
        )
        passed = (
            checks["frequency_reference_relative"] < 0.03
            and checks["buckling_reference_relative"] < 0.04
            and checks["last_mesh_change_relative"] < 0.015
            and checks["minimum_shape_mac"] > 0.99
            and checks["density_scaling_relative"] < 2e-5
            and checks["load_scaling_relative"] < 2e-5
        )
        report.update(
            checks=checks,
            passed=passed,
            status="benchmarks_passed" if passed else "benchmarks_failed",
            reference_frequency_hz=frequency.tolist(),
            reference_buckling_factor=factors.tolist(),
        )
        return folder, report
    except Exception as exc:
        report.update(error=str(exc))
        raise
    finally:
        # This batch indexes nested immutable archives; each has its own seal.
        (folder / "acceptance.json").write_text(
            json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8"
        )
        seal_run(folder, report)
