"""Fresh native studies against finite-elastic and small-strain plastic limits."""

from .engineering_runs import new_run, seal_run
from .calculix import calculix_executable
from .nonlinear_studies import NonlinearStudyRequest, run_nonlinear_study
from .nonlinear_study_archives import read_nonlinear_study
from .solids import SolidGeometry


def nonlinear_study_acceptance(root="runs", *, executable=None):
    geometry = SolidGeometry(length_m=.06, width_m=.03, height_m=.02, mesh_size_m=.025)
    base = NonlinearStudyRequest(geometry=geometry, tolerance_relative=.001)
    folder = new_run(base, root, "nonlinear-study-acceptance")
    report = dict(kind="nonlinear_study_acceptance", passed=False, status="failed", studies=[])
    try:
        try:
            binary = calculix_executable(executable)
        except (ValueError, OSError) as exc:
            report.update(status="native_unavailable", error=str(exc))
            return folder, report
        elastic_modulus, area, length, stretch = 70e9, .03*.02, .06, 1.1
        force = .5 * elastic_modulus * (stretch**3 - stretch) * area
        curve = [dict(true_yield_stress_pa=70e6, equivalent_plastic_strain=0),
                 dict(true_yield_stress_pa=210e6, equivalent_plastic_strain=.02)]
        for name, load, plastic, reference, limit in [
            ("finite_elastic", force, [], stretch - 1, 1e-4),
            ("plastic", 84e6 * area, curve, 84e6/elastic_modulus + (84e6-70e6)/7e9, .015),
        ]:
            data = base.model_dump()
            data.update(force_n=load, plastic_curve=plastic)
            path, _ = run_nonlinear_study(NonlinearStudyRequest.model_validate(data), folder / "studies", executable=binary)
            checked = read_nonlinear_study(path)
            final = checked["results"]["mesh"]["levels"][-1]
            strain = final["end_displacement_m"] / length
            error = abs(strain / reference - 1)
            passed = (checked["results"]["criteria_met"] and error <= limit
                      and (name != "plastic" or final["max_equivalent_plastic_strain"] > .001))
            report["studies"].append(dict(
                name=name, directory=path.relative_to(folder).as_posix(), passed=passed,
                analytical_strain_reference=reference, actual_strain=strain,
                reference_error_relative=error, reference_limit_relative=limit,
                criteria_met=checked["results"]["criteria_met"],
                unique_native_solves=checked["results"]["unique_native_solves"],
                executable_sha256=final["executable_sha256"],
            ))
        report["passed"] = all(study["passed"] for study in report["studies"])
        report["status"] = "benchmarks_passed" if report["passed"] else "benchmarks_failed"
        report["references"] = [
            "Finite elastic: P11 = E/2 * (lambda^3-lambda), homogeneous uniaxial St Venant-Kirchhoff stretch.",
            "Plastic: epsilon = sigma/E + (sigma-sigma_y)/H, an approximate small-strain limit, not a finite-strain identity.",
        ]
    except Exception as exc:
        report["error"] = str(exc)
    finally:
        seal_run(folder, report)
    return folder, report
