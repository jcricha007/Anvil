"""Fresh native forced-response references and mode-count qualification."""

import json
import numpy as np
from .forced_dynamics import ForcedDynamicsRequest, default_forced_request
from .forced_dynamics_native import solve_forced_dynamics
from .forced_dynamics_archives import read_forced_run
from .forced_dynamics_studies import (
    ForcedModeStudy,
    run_forced_mode_study,
    read_forced_mode_study,
)
from .calculix import calculix_executable
from .engineering_runs import new_run, seal_run
from .eigen_results import eigen_result
from .modal_participation import modal_matrix
from .solids import SolidForce
from .models import SolveError


def require(condition, message):
    if not condition:
        raise SolveError(message)


def forced_dynamics_acceptance(root="runs", *, executable=None, require_native=False):
    original = default_forced_request()
    folder = new_run(original, root, "forced-acceptance")
    report = dict(
        kind="forced_dynamics_acceptance", status="failed", passed=False, benchmarks=[]
    )
    try:
        try:
            binary = calculix_executable(executable)
        except (ValueError, OSError) as exc:
            report.update(status="native_unavailable", error=str(exc))
            return folder, report

        def run(name, request):
            path = solve_forced_dynamics(request, folder / name, executable=binary)
            loaded = read_forced_run(path)
            report["benchmarks"].append(
                dict(
                    name=name,
                    directory=path.relative_to(folder).as_posix(),
                    passed=True,
                )
            )
            return path, loaded

        zero = original.model_dump()
        zero["load_factors"] = [0] * 5
        _, zr = run("zero", ForcedDynamicsRequest.model_validate(zero))
        require(
            all(
                not np.any(f["displacement_m"]) and not np.any(f["velocity_m_s"])
                for f in zr["result"]["frames"]
            ),
            "Zero-force response must remain at rest.",
        )
        path, demo = run("damped_pulse", original)
        report["demo_directory"] = path.relative_to(folder).as_posix()
        energy = np.array(
            [
                f["kinetic_energy_j"] + f["strain_energy_j"]
                for f in demo["result"]["frames"]
            ]
        )
        require(
            np.max(np.diff(energy[19:])) < 1e-5 * energy.max(),
            "Damped free response gained mechanical energy.",
        )
        require(
            energy[-1] < 0.8 * energy[19],
            "Damped free response did not dissipate the expected energy.",
        )
        undamped = original.model_dump()
        undamped["damping_ratio"] = 0
        _, undamped_result = run(
            "undamped_pulse", ForcedDynamicsRequest.model_validate(undamped)
        )
        ue = np.array(
            [
                f["kinetic_energy_j"] + f["strain_energy_j"]
                for f in undamped_result["result"]["frames"]
            ]
        )
        require(
            np.ptp(ue[19:]) / max(ue) < 2e-5,
            "Undamped free response did not conserve mechanical energy.",
        )
        doubled = original.model_dump()
        doubled["load_factors"] = [2 * v for v in original.load_factors]
        _, double_result = run(
            "force_scaling", ForcedDynamicsRequest.model_validate(doubled)
        )
        scale_error = 0.0
        for key in ["displacement_m", "velocity_m_s", "ip_stress_pa"]:
            a = np.array([f[key] for f in demo["result"]["frames"]])
            b = np.array([f[key] for f in double_result["result"]["frames"]])
            scale_error = max(
                scale_error,
                float(np.max(abs(b - 2 * a)) / max(np.max(abs(2 * a)), 1e-20)),
            )
        require(
            scale_error < 2e-4,
            "Force doubling did not double displacement, velocity and stress.",
        )
        report["force_scaling_relative"] = scale_error
        finer = original.model_dump()
        finer["dt_s"] /= 2
        finer["load_factors"] = np.interp(
            np.arange(241) * finer["dt_s"], original.times, original.load_factors
        ).tolist()
        _, fine = run(
            "half_sample_interval", ForcedDynamicsRequest.model_validate(finer)
        )
        a = np.array([f["displacement_m"] for f in demo["result"]["frames"]])
        b = np.array([f["displacement_m"] for f in fine["result"]["frames"][1::2]])
        report["same_piecewise_linear_history_relative"] = float(
            np.max(abs(a - b)) / np.max(abs(a))
        )
        require(
            report["same_piecewise_linear_history_relative"] < 2e-4,
            "Halving the sample interval changed common-time displacement excessively.",
        )
        # Excite only the first native mode using f = M phi. The benchmark's
        # step-response formula is independent of the ramp-state audit routine.
        basis = eigen_result(original.eigen_request(), path)
        mass, indices = modal_matrix(original.eigen_request(), path)
        shape = np.array(basis["modes"][0]["shape_unit_peak"]).ravel()
        vector = shape[indices]
        phi = vector / np.sqrt(vector @ mass.dot(vector))
        full_phi = shape / np.sqrt(vector @ mass.dot(vector))
        full_force = np.zeros(shape.size)
        full_force[indices] = mass.dot(phi)
        omega = np.sqrt(basis["modes"][0]["eigenvalue"])
        for damping in (0.0, 0.05):
            d = original.model_dump()
            d.update(
                dt_s=float(2 * np.pi / omega / 50),
                load_factors=[1] * 151,
                damping_ratio=damping,
            )
            d["case"]["surface_loads"] = []
            d["case"]["forces"] = [
                SolidForce(node=i, force_n=tuple(row)).model_dump()
                for i, row in enumerate(full_force.reshape(-1, 3))
                if np.any(row)
            ]
            request = ForcedDynamicsRequest.model_validate(d)
            _, loaded = run("first_mode_step_" + str(damping), request)
            t = request.times[1:]
            wd = omega * np.sqrt(1 - damping * damping)
            q = (
                1
                - np.exp(-damping * omega * t)
                * (
                    np.cos(wd * t)
                    + damping / np.sqrt(1 - damping * damping) * np.sin(wd * t)
                )
            ) / omega**2
            expected = q[:, None] * full_phi[None, :]
            actual = np.array(
                [f["displacement_m"] for f in loaded["result"]["frames"]]
            ).reshape(len(t), -1)
            error = float(np.max(abs(actual - expected)) / np.max(abs(expected)))
            report["benchmarks"][-1]["closed_form_displacement_relative"] = error
            require(
                error < 2e-4,
                f"First-mode step response differs from the closed form at damping {damping}.",
            )
        study = run_forced_mode_study(
            ForcedModeStudy(response=original), folder / "study", executable=binary
        )
        loaded = read_forced_mode_study(study)
        report["study_directory"] = study.relative_to(folder).as_posix()
        report["benchmarks"].append(
            dict(
                name="mode_count_study",
                directory=report["study_directory"],
                passed=loaded["result"]["criteria_met"],
                changes=loaded["result"]["changes"],
            )
        )
        report.update(
            passed=all(b["passed"] for b in report["benchmarks"]),
            status="benchmarks_passed"
            if all(b["passed"] for b in report["benchmarks"])
            else "benchmarks_failed",
        )
        return folder, report
    except Exception as exc:
        report["error"] = str(exc)
        raise
    finally:
        (folder / "acceptance.json").write_text(
            json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8"
        )
        seal_run(folder, report)
