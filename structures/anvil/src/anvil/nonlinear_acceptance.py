"""Native qualification against homogeneous finite and small-strain limits."""

import json
import numpy as np
from .solids import SolidGeometry, SolidMesh, solid_preset
from .solid_nonlinear import SolidNonlinearRequest, solve_nonlinear
from .nonlinear_archives import read_nonlinear_run
from .solid_meshing import mesh_solid
from .engineering_runs import new_run, seal_run
from .calculix import calculix_executable


def nonlinear_acceptance(root="runs", *, executable=None, require_native=False):
    geometry = SolidGeometry(
        length_m=0.06, width_m=0.03, height_m=0.02, mesh_size_m=0.025
    )
    folder = new_run(geometry, root, "nonlinear-acceptance")
    report = dict(kind="nonlinear_acceptance", passed=False, status="failed", levels=[])
    try:
        try:
            binary = calculix_executable(executable)
        except (ValueError, OSError) as exc:
            report.update(status="native_unavailable", error=str(exc))
            return folder, report
        e, area, length = 70e9, 0.03 * 0.02, 0.06
        stretch = 1.1
        nominal = 0.5 * e * (stretch**3 - stretch)
        yield_stress, hardening, plastic_nominal = 70e6, 7e9, 84e6
        small_strain_plastic = (
            plastic_nominal / e + (plastic_nominal - yield_stress) / hardening
        )
        curve = [
            dict(true_yield_stress_pa=yield_stress, equivalent_plastic_strain=0),
            dict(
                true_yield_stress_pa=yield_stress + hardening * 0.02,
                equivalent_plastic_strain=0.02,
            ),
        ]
        for size in [0.025, 0.018, 0.012]:
            meshdir = mesh_solid(
                geometry.model_copy(update=dict(mesh_size_m=size)), folder / "meshes"
            )
            mesh = SolidMesh.model_validate_json(
                (meshdir / "mesh.json").read_text(encoding="utf-8")
            )
            tip = mesh.region_nodes("xmax")
            values = {}
            for label, force, plastic in [
                ("large_elastic", nominal * area, []),
                ("plastic", plastic_nominal * area, curve),
            ]:
                case = solid_preset(mesh, "tension", force)
                case.material.young_modulus_pa = e
                request = SolidNonlinearRequest(case=case, plastic_curve=plastic)
                p = solve_nonlinear(request, folder / "levels", executable=binary)
                result = read_nonlinear_run(p)["result"]
                f = result["frames"][-1]
                values[label] = dict(
                    directory=p.relative_to(folder).as_posix(),
                    axial_strain=float(np.mean(np.asarray(f["displacement_m"])[tip, 0]))
                    / length,
                    maximum_plastic_strain=float(
                        np.max(f["ip_equivalent_plastic_strain"])
                    ),
                )
                if size == 0.012:
                    fine = request.model_copy(deep=True)
                    fine.initial_increment = 0.05
                    fine.maximum_increment = 0.05
                    fp = solve_nonlinear(
                        fine, folder / "increment-refinement", executable=binary
                    )
                    ff = read_nonlinear_run(fp)["result"]["frames"][-1]
                    values[label]["half_increment_axial_strain"] = (
                        float(np.mean(np.asarray(ff["displacement_m"])[tip, 0]))
                        / length
                    )
                    values[label]["half_increment_directory"] = fp.relative_to(
                        folder
                    ).as_posix()
            report["levels"].append(
                dict(
                    mesh_size_m=size,
                    nodes=len(mesh.nodes),
                    elements=len(mesh.tetrahedra),
                    **values
                )
            )
        last, previous = report["levels"][-1], report["levels"][-2]
        checks = dict(
            finite_stretch_reference_relative=abs(
                last["large_elastic"]["axial_strain"] / (stretch - 1) - 1
            ),
            plastic_small_strain_limit_relative=abs(
                last["plastic"]["axial_strain"] / small_strain_plastic - 1
            ),
            last_mesh_change_relative=max(
                abs(last[k]["axial_strain"] / previous[k]["axial_strain"] - 1)
                for k in ["large_elastic", "plastic"]
            ),
            half_increment_change_relative=max(
                abs(
                    last[k]["half_increment_axial_strain"] / last[k]["axial_strain"] - 1
                )
                for k in ["large_elastic", "plastic"]
            ),
        )
        limits = dict(
            finite_stretch_reference_relative=1e-4,
            plastic_small_strain_limit_relative=0.015,
            last_mesh_change_relative=1e-4,
            half_increment_change_relative=1e-3,
        )
        report.update(
            checks=checks,
            limits=limits,
            analytical_references=dict(
                finite_stretch=stretch,
                finite_elastic_nominal_stress_pa=nominal,
                finite_elastic_nominal_formula="P11 = E/2 * (lambda^3 - lambda), free lateral contraction, St Venant-Kirchhoff material",
                plastic_small_strain_limit=small_strain_plastic,
                plastic_limit_formula="epsilon = sigma/E + (sigma-sigma_y)/H; approximate small-strain limit, not a finite-strain identity",
            ),
            passed=all(checks[k] <= limits[k] for k in checks)
            and last["plastic"]["maximum_plastic_strain"] > 0.001,
        )
        report["status"] = (
            "benchmarks_passed" if report["passed"] else "benchmarks_failed"
        )
        return folder, report
    except Exception as exc:
        report["error"] = str(exc)
        return folder, report
    finally:
        # Child runs own their inventories; this report is a benchmark summary.
        (folder / "acceptance.json").write_text(
            json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8"
        )
        seal_run(folder, report)
