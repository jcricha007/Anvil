"""Fresh native bonded-body analytical references and refinement checks."""

from .assembly_meshing import BondedBarRequest, BondedBarSegment, run_bonded_bar
from .assembly_archives import read_assembly_run
from .models import Material
from .calculix import calculix_executable, solve_solid
from .solid_archives import read_solid_run
from .solid_studies import end_displacement
from .engineering_runs import new_run, seal_run
import numpy as np


def assembly_acceptance(root="runs", *, executable=None):
    base = BondedBarRequest(
        segments=[BondedBarSegment(name="left", length_m=.04, material=Material(name="Verification E70 nu0", young_modulus_pa=70e9, poisson_ratio=0)),
                  BondedBarSegment(name="right", length_m=.06, material=Material(name="Verification E210 nu0", young_modulus_pa=210e9, poisson_ratio=0))],
        width_m=.02, height_m=.02, mesh_size_m=.015, force_n=1000,
    )
    folder = new_run(base, root, "assembly-acceptance")
    report = dict(kind="bonded_assembly_acceptance", passed=False, status="failed", benchmarks=[])
    try:
        try:
            binary = calculix_executable(executable)
        except (ValueError, OSError) as exc:
            report.update(status="native_unavailable", error=str(exc))
            return folder, report
        for label, data in [("two_material_coarse", base.model_dump()),
                            ("two_material_fine", dict(base.model_dump(), mesh_size_m=.01))]:
            request = BondedBarRequest.model_validate(data)
            path = run_bonded_bar(request, folder, executable=binary)
            loaded = read_assembly_run(path)
            c, r = loaded["case"], loaded["result"]
            end = end_displacement(c, r, "tension")
            reference = base.force_n/(base.width_m*base.height_m)*sum(s.length_m/s.material.young_modulus_pa for s in base.segments)
            error = abs(end/reference-1)
            expected_bond = np.array([base.force_n, 0, 0])
            force_error = float(np.linalg.norm(np.array(r["bonds"][0]["force_on_a_n"])-expected_bond)/base.force_n)
            energy_error = abs(r["strain_energy_j"]/(.5*base.force_n*reference)-1)
            report["benchmarks"].append(dict(name=label, directory=path.relative_to(folder).as_posix(),
                passed=r["passed"] and max(error, force_error, energy_error) <= 2e-4,
                elements=len(c.mesh.tetrahedra), end_displacement_m=end, reference_end_displacement_m=reference,
                displacement_error_relative=error, interface_force_error_relative=force_error,
                energy_error_relative=energy_error, executable_sha256=loaded["report"]["executable_sha256"]))
        coarse, fine = report["benchmarks"]
        report["refinement_change_relative"] = abs(fine["end_displacement_m"]/coarse["end_displacement_m"]-1)
        report["refinement_passed"] = fine["elements"] > coarse["elements"] and report["refinement_change_relative"] <= 2e-4

        # Same mesh and material: an explicit internal bond must reproduce the
        # monolithic result. Cantilever loading exercises transverse force/moment.
        data = base.model_dump()
        data.update(mode="cantilever", force_n=-100, mesh_size_m=.015)
        for segment in data["segments"]:
            segment["material"] = dict(young_modulus_pa=70e9, poisson_ratio=.3)
        path = run_bonded_bar(BondedBarRequest.model_validate(data), folder, executable=binary)
        loaded = read_assembly_run(path)
        monolithic_path = solve_solid(loaded["case"].mechanical_case(), folder, executable=binary)
        monolithic = read_solid_run(monolithic_path)
        u = np.asarray(loaded["result"]["displacement_m"])
        difference = float(np.max(abs(u-np.asarray(monolithic["result"]["displacement_m"]))))/max(float(np.max(abs(u))), 1e-300)
        report["benchmarks"].append(dict(name="homogeneous_cantilever_monolithic_limit", directory=path.relative_to(folder).as_posix(),
            reference_directory=monolithic_path.relative_to(folder).as_posix(), passed=difference <= 2e-4,
            displacement_error_relative=difference, executable_sha256=loaded["report"]["executable_sha256"]))
        report["passed"] = report["refinement_passed"] and all(b["passed"] for b in report["benchmarks"])
        report["status"] = "benchmarks_passed" if report["passed"] else "benchmarks_failed"
    except Exception as exc:
        report["error"] = str(exc)
    finally:
        seal_run(folder, report)
    return folder, report
