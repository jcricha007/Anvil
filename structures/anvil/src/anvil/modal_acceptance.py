"""Fresh CalculiX/Gmsh references for mass participation and modal tracking."""

import numpy as np
from .modal_studies import ModalStudyRequest, run_modal_study
from .modal_study_archives import read_modal_study
from .eigen_archives import read_eigen_run
from .solid_eigen import solve_eigen
from .solids import SolidGeometry
from .calculix import calculix_executable
from .engineering_runs import new_run
from .nonlinear_study_archives import seal_study, check_study_budget


def modal_acceptance(root="runs", *, executable=None, require_native=False):
    folder = new_run(ModalStudyRequest(), root, "modal-acceptance")
    report = dict(kind="modal_acceptance", passed=False, status="failed", studies=[])
    try:
        try:
            binary = calculix_executable(executable)
        except (ValueError, OSError) as exc:
            report.update(status="native_unavailable", error=str(exc))
            return folder, report
        references = []
        for width in (0.03, 0.02):
            r = ModalStudyRequest(
                geometry=SolidGeometry(
                    length_m=0.5, width_m=width, height_m=0.02, mesh_size_m=0.05
                )
            )
            path, _ = run_modal_study(r, folder / "studies", executable=binary)
            loaded = read_modal_study(path)
            result = loaded["results"]
            fine = read_eigen_run(path / result["levels"][-1]["run_directory"])
            references.append(fine)
            # Euler-Bernoulli first bending pair is a slender-beam limit, not an exact 3D solution.
            g = r.geometry
            inertia = (
                np.array([g.width_m * g.height_m**3, g.height_m * g.width_m**3]) / 12
            )
            expected = np.sort(
                1.875104068711961**2
                / (2 * np.pi * g.length_m**2)
                * np.sqrt(
                    r.material.young_modulus_pa
                    * inertia
                    / (r.density_kg_m3 * g.width_m * g.height_m)
                )
            )
            actual = np.array([m["frequency_hz"] for m in fine["result"]["modes"][:2]])
            # The first bending mode's physical-mass fraction approaches 0.61308 in the beam limit.
            effective = np.sum(
                [m["effective_mass_kg"] for m in fine["participation"]["modes"][:2]],
                axis=0,
            )
            fraction = effective[1:] / fine["participation"]["physical_mesh_mass_kg"]
            checks = dict(
                frequency_beam_limit_relative=float(np.max(abs(actual / expected - 1))),
                first_pair_beam_mass_fraction_error=float(
                    np.max(abs(fraction - 0.61307609))
                ),
                minimum_tracking_correlation=min(
                    g["minimum_correlation"]
                    for t in result["transitions"]
                    for g in t["groups"]
                ),
                cluster_tracking_exercised=any(
                    g["kind"] == "eigenspace"
                    for t in result["transitions"]
                    for g in t["groups"]
                ),
            )
            passed = (
                result["criteria_met"]
                and checks["frequency_beam_limit_relative"] < 0.03
                and checks["first_pair_beam_mass_fraction_error"] < 0.015
                and (width != 0.02 or checks["cluster_tracking_exercised"])
            )
            report["studies"].append(
                dict(
                    directory=path.relative_to(folder).as_posix(),
                    name="rectangular" if width == 0.03 else "square",
                    passed=bool(passed),
                    checks=checks,
                )
            )
            check_study_budget(folder)
        original = references[0]
        scaled = original["request"].model_copy(deep=True)
        scaled.density_kg_m3 *= 4
        path = solve_eigen(scaled, folder / "density-scaling", executable=binary)
        dense = read_eigen_run(path)
        f0 = np.array([m["frequency_hz"] for m in original["result"]["modes"]])
        f1 = np.array([m["frequency_hz"] for m in dense["result"]["modes"]])
        p0, p1 = original["participation"], dense["participation"]
        e0, e1 = [
            np.array([m["effective_mass_kg"] for m in p["modes"]]) for p in (p0, p1)
        ]
        checks = dict(
            density_frequency_relative=float(np.max(abs(2 * f1 / f0 - 1))),
            density_effective_mass_scaled=float(
                np.max(abs(e1 / 4 - e0) / p0["reference_mass_kg"])
            ),
        )
        report.update(
            checks=checks, density_directory=path.relative_to(folder).as_posix()
        )
        passed = all(s["passed"] for s in report["studies"]) and all(
            v < 2e-5 for v in checks.values()
        )
        report.update(
            passed=bool(passed),
            status="benchmarks_passed" if passed else "benchmarks_failed",
        )
        check_study_budget(folder)
    except Exception as exc:
        report.update(error=str(exc), status="failed")
    finally:
        seal_study(folder, report)
    return folder, report
