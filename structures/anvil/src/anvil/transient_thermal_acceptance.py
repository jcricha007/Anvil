"""Fresh native conservation, analytical references and time/mesh sensitivity."""

import numpy as np
from .transient_thermal_meshing import (
    TransientBarRequest,
    mesh_transient_bar,
    run_transient_bar,
    default_transient_bar,
)
from .transient_thermal import TransientThermalCase
from .transient_thermal_native import solve_transient_thermal
from .transient_thermal_archives import read_transient_run
from .transient_thermal_studies import (
    TransientThermalStudy,
    run_timestep_study,
    read_timestep_study,
    refined_case,
)
from .thermal_solid_native import elmer_executable
from .engineering_runs import new_run
from .nonlinear_study_archives import seal_study
from .beam_archives import _bytes


def ramp_temperature(x, time, *, length=0.04, alpha=1e-5, slope=1):
    """1D slab, both ends ramp from a uniform initial 300 K; insulated sides."""
    n = np.arange(1, 2000, 2, dtype=float)
    waves = np.sin(np.pi * np.asarray(x)[:, None] * n / length)
    correction = (
        waves * ((1 - np.exp(-alpha * (np.pi * n / length) ** 2 * time)) / n**3)
    ).sum(axis=1)
    return 300 + slope * time - 4 * slope * length**2 / (alpha * np.pi**3) * correction


def reference_recipe(mode):
    times = [0, 1, 2, 4]
    d = dict(
        segments=[
            dict(
                name="slab",
                length_m=0.04,
                conductivity_w_mk=20,
                density_kg_m3=2000,
                specific_heat_j_kgk=1000,
                heat_source_w_m3=[2e6] * 4,
            )
        ],
        width_m=0.01,
        height_m=0.01,
        mesh_size_m=0.008,
        time_points_s=times,
        initial_temperature_k=300,
        boundaries=[],
    )
    if mode == "uniform":
        d["segments"][0]["heat_source_w_m3"] = [0] * 4
    if mode == "ramp_source":
        d["segments"][0]["heat_source_w_m3"] = [t * 2e6 for t in times]
    if mode in ("flux", "temperature_ramp"):
        d["segments"][0]["heat_source_w_m3"] = [0] * 4
        d["boundaries"] = (
            [dict(kind="heat_flux", region="xmax", inward_flux_w_m2=[1000] * 4)]
            if mode == "flux"
            else [
                dict(
                    kind="temperature", region=r, temperature_k=[300 + t for t in times]
                )
                for r in ("xmin", "xmax")
            ]
        )
    return TransientBarRequest.model_validate(d)


def transient_acceptance(root="runs", *, executable=None):
    folder = new_run(default_transient_bar(), root, "transient-thermal-acceptance")
    report = dict(
        kind="transient_thermal_acceptance",
        passed=False,
        status="failed",
        benchmarks=[],
    )
    try:
        try:
            binary = elmer_executable(executable)
        except (ValueError, OSError) as exc:
            report.update(status="native_unavailable", error=str(exc))
            return folder, report
        for mode in ("uniform", "heating", "ramp_source", "flux"):
            recipe = reference_recipe(mode)
            path = run_transient_bar(recipe, folder, executable=binary)
            loaded = read_transient_run(path)
            r = loaded["result"]
            volume = 0.04 * 0.01 * 0.01
            temp, energy, errors = 300.0, 0.0, []
            for i, s in enumerate(r["steps"], 1):
                q = recipe.segments[0].heat_source_w_m3[i]
                temp += q * s["dt_s"] / 2e6
                energy += (1000 * 0.01**2 if mode == "flux" else q * volume) * s["dt_s"]
                errors.append(abs(s["stored_energy_change_j"] - energy))
                if mode != "flux":
                    errors.append(
                        float(np.max(abs(np.array(s["temperature_k"]) - temp)))
                    )
            error = max(errors)
            report["benchmarks"].append(
                dict(
                    name=mode,
                    directory=path.relative_to(folder).as_posix(),
                    passed=error < 1e-6,
                    maximum_reference_error=error,
                    reference="uniform Kelvin temperature and energy J"
                    if mode != "flux"
                    else "integrated inward flux energy J",
                )
            )
        # A real transient diffusion profile with independent continuum series.
        r = reference_recipe("temperature_ramp").model_dump()
        r["time_points_s"] = list(np.linspace(0, 20, 11))
        r["segments"][0]["heat_source_w_m3"] = [0] * 11
        for b in r["boundaries"]:
            b["temperature_k"] = [300 + t for t in r["time_points_s"]]
        recipe = TransientBarRequest.model_validate(r)
        mesh = mesh_transient_bar(recipe, folder)
        base = TransientThermalCase.model_validate_json(_bytes(mesh / "case.json"))
        errors = []
        for factor in (1, 2, 4):
            path = solve_transient_thermal(
                refined_case(base, factor), folder, executable=binary
            )
            loaded = read_transient_run(path)
            final = loaded["result"]["steps"][-1]
            ref = ramp_temperature(np.asarray(base.mesh.nodes)[:, 0], 20)
            error = float(np.max(abs(np.asarray(final["temperature_k"]) - ref)))
            errors.append(error)
            report["benchmarks"].append(
                dict(
                    name=f"slab_ramp_dt_{2 / factor:g}",
                    directory=path.relative_to(folder).as_posix(),
                    passed=error < 0.5,
                    maximum_temperature_error_k=error,
                )
            )
        report["temporal_error_reduction"] = (
            errors[-1] < 0.65 * errors[-2] and errors[-2] < 0.65 * errors[0]
        )
        fine = recipe.model_dump()
        fine["mesh_size_m"] = 0.005
        fine_mesh = mesh_transient_bar(TransientBarRequest.model_validate(fine), folder)
        fine_case = TransientThermalCase.model_validate_json(
            _bytes(fine_mesh / "case.json")
        )
        fine_path = solve_transient_thermal(
            refined_case(fine_case, 4), folder, executable=binary
        )
        loaded = read_transient_run(fine_path)
        error = float(
            np.max(
                abs(
                    np.asarray(loaded["result"]["steps"][-1]["temperature_k"])
                    - ramp_temperature(np.asarray(fine_case.mesh.nodes)[:, 0], 20)
                )
            )
        )
        # Time error remains present: this check is a bounded spatial comparison,
        # not a claim that timestep error vanishes when refining the mesh.
        report["benchmarks"].append(
            dict(
                name="slab_ramp_refined_mesh",
                directory=fine_path.relative_to(folder).as_posix(),
                passed=error < 0.15
                and len(fine_case.mesh.tetrahedra) > len(base.mesh.tetrahedra),
                maximum_temperature_error_k=error,
            )
        )
        demo = run_transient_bar(default_transient_bar(), folder, executable=binary)
        report["demo_directory"] = demo.relative_to(folder).as_posix()
        report["benchmarks"].append(
            dict(
                name="two_material_heating_cooling",
                directory=report["demo_directory"],
                passed=read_transient_run(demo)["result"]["passed"],
            )
        )
        study = run_timestep_study(TransientThermalStudy(), folder, executable=binary)
        study_result = read_timestep_study(study)
        report["study_directory"] = study.relative_to(folder).as_posix()
        report["study_status"] = study_result["report"]["status"]
        report["benchmarks"].append(
            dict(
                name="timestep_study",
                directory=report["study_directory"],
                passed=study_result["result"]["criteria_met"],
            )
        )
        report["passed"] = bool(
            report["temporal_error_reduction"]
            and all(b["passed"] for b in report["benchmarks"])
        )
        report["status"] = (
            "benchmarks_passed" if report["passed"] else "benchmarks_failed"
        )
    except Exception as exc:
        report["error"] = str(exc)
    finally:
        seal_study(folder, report)
    return folder, report
