"""Fresh native displacement control against axial bar and series-bar formulas."""

import json
import numpy as np
from .models import Material
from .solids import SolidGeometry, SolidMesh, SolidCase, SolidSupport, SolidSurfaceLoad
from .solid_meshing import mesh_solid
from .assembly_meshing import BondedBarRequest, BondedBarSegment, mesh_bonded_bar
from .assemblies import BondedAssemblyCase
from .calculix import calculix_executable
from .engineering_runs import new_run
from .mystran_native import NativeCheckError
from .structural_projects import StructuralProject, project_from_case
from .structural_project_runs import run_structural_project, read_structural_project_run
from .displacement import solve_displacement, read_displacement_run


def axial_project(case, *, displacement=5e-6, mixed_force=200.0):
    """Keep the exact mesh/materials; replace the load with named actuator cases."""
    data = project_from_case(case).model_dump()
    supports = data["cases"][0]["boundaries"]
    actuator = dict(
        name="Actuator", selection="xmax", displacement_m=[displacement, None, None]
    )
    data["name"] = "Axial displacement and mixed-load project"
    data["cases"] = [
        dict(name="Extension", boundaries=[*supports, actuator], factors=[0.5, 1.0]),
        dict(
            name="Mixed",
            boundaries=[*supports, actuator],
            loads=[dict(selection="xmax", total_force_n=[mixed_force, 0, 0])],
            factors=[0.5, 1.0],
        ),
        dict(
            name="Compression",
            boundaries=[
                *supports,
                dict(actuator, displacement_m=[-displacement, None, None]),
            ],
            factors=[1.0],
        ),
        dict(
            name="Force",
            boundaries=supports,
            loads=[dict(selection="xmax", total_force_n=[1000, 0, 0])],
            factors=[1.0],
        ),
    ]
    return StructuralProject.model_validate(data)


def structural_project_acceptance(root="runs", *, executable=None):
    geometry = SolidGeometry(
        length_m=0.08, width_m=0.02, height_m=0.02, mesh_size_m=0.021
    )
    folder = new_run(geometry, root, "structural-acceptance")
    report = dict(
        kind="structural_project_acceptance", status="failed", passed=False, runs=[]
    )
    try:
        try:
            binary = calculix_executable(executable)
        except (ValueError, OSError) as exc:
            report.update(status="native_unavailable", error=str(exc))
            return folder, report
        area = 0.02**2
        length = 0.08
        young = 70e9
        delta = 5e-6
        cases = []
        for size in (0.021, 0.013):
            path = mesh_solid(
                geometry.model_copy(update=dict(mesh_size_m=size)), folder / "meshes"
            )
            mesh = SolidMesh.model_validate_json(
                (path / "mesh.json").read_text(encoding="utf-8")
            )
            cases.append(
                (
                    SolidCase(
                        mesh=mesh,
                        material=Material(young_modulus_pa=young, poisson_ratio=0),
                        supports=[
                            SolidSupport(node=n) for n in mesh.region_nodes("xmin")
                        ],
                        surface_loads=[
                            SolidSurfaceLoad(region="xmax", total_force_n=(1000, 0, 0))
                        ],
                    ),
                    area * young / length,
                    "single",
                )
            )
        recipe = BondedBarRequest(
            segments=[
                BondedBarSegment(
                    name="left",
                    length_m=0.04,
                    material=Material(
                        name="Al reference", young_modulus_pa=young, poisson_ratio=0
                    ),
                ),
                BondedBarSegment(
                    name="right",
                    length_m=0.04,
                    material=Material(
                        name="Steel reference", young_modulus_pa=210e9, poisson_ratio=0
                    ),
                ),
            ],
            width_m=0.02,
            height_m=0.02,
            mesh_size_m=0.018,
        )
        path = mesh_bonded_bar(recipe, folder / "meshes")
        case = BondedAssemblyCase.model_validate_json(
            (path / "case.json").read_text(encoding="utf-8")
        )
        cases.append((case, area / (0.04 / young + 0.04 / 210e9), "composite"))
        errors = []
        work_errors = []
        bond_errors = []
        duality = []
        last = None
        for case, stiffness, label in cases:
            project = axial_project(case)
            path = run_structural_project(
                project, folder / "projects", executable=binary
            )
            loaded = read_structural_project_run(path)
            last = loaded
            report["runs"].append(
                dict(
                    label=label, directory=str(path), elements=len(case.mesh.tetrahedra)
                )
            )
            for row, child in zip(loaded["result"]["rows"], loaded["children"]):
                f = row["factor"]
                kind = row["case"]
                if kind == "Force":
                    nodes = case.mesh.region_nodes("xmax")
                    observed = np.asarray(child["result"]["displacement_m"])[nodes, 0]
                    duality.append(
                        float(np.max(np.abs(observed / (1000 / stiffness) - 1)))
                    )
                    continue
                imposed = delta * f * (-1 if kind == "Compression" else 1)
                applied = 200 * f if kind == "Mixed" else 0
                actuator = next(b for b in row["boundaries"] if b["name"] == "Actuator")
                expected = stiffness * imposed - applied
                errors.append(
                    abs(actuator["reaction_n"][0] - expected)
                    / (stiffness * abs(imposed))
                )
                expected_energy = 0.5 * stiffness * imposed**2
                work_errors.extend(
                    [
                        abs(row["strain_energy_j"] / expected_energy - 1),
                        abs(
                            (
                                row["applied_force_work_j"]
                                + row["prescribed_reaction_work_j"]
                            )
                            / expected_energy
                            - 1
                        ),
                    ]
                )
                if label == "composite":
                    bond = child["result"]["bonds"][0]
                    bond_errors.append(
                        abs(
                            abs(bond["force_on_a_n"][0]) / (stiffness * abs(imposed))
                            - 1
                        )
                    )
        # A freely contracting bar checks nonzero nu and all three global axes.
        from .solids import solid_preset
        from .structural_projects import compile_case
        from .io import case_digest

        poisson_case = solid_preset(cases[0][0].mesh, "tension", 1000)
        poisson_case.material = Material(young_modulus_pa=young, poisson_ratio=0.3)
        poisson_project = axial_project(poisson_case)
        source = compile_case(poisson_project, poisson_project.cases[0]).model_dump(
            mode="json"
        )
        axis_errors = []
        for axis in range(3):
            import copy

            rotated = copy.deepcopy(source)
            base = rotated["case"]
            base["mesh"]["nodes"] = np.roll(
                np.asarray(source["case"]["mesh"]["nodes"]), axis, axis=1
            ).tolist()
            base["mesh"]["provenance"] = dict(
                operation="cyclic coordinate permutation reference",
                source_mesh_sha256=case_digest(poisson_case.mesh),
                shift=axis,
            )
            for support in base["supports"]:
                support["dofs"] = [(d - 1 + axis) % 3 + 1 for d in support["dofs"]]
            for prescribed in rotated["prescribed"]:
                prescribed["dof"] = (prescribed["dof"] - 1 + axis) % 3 + 1
            path = solve_displacement(
                rotated, folder / "poisson-axes", executable=binary
            )
            checked = read_displacement_run(path)
            nodes = poisson_case.mesh.region_nodes("xmax")
            force = np.asarray(checked["result"]["reaction_n"])[nodes, axis].sum()
            axis_errors.append(abs(force / (area * young / length * delta) - 1))
            report["runs"].append(
                dict(
                    label="poisson_" + "XYZ"[axis],
                    directory=str(path),
                    elements=len(poisson_case.mesh.tetrahedra),
                )
            )
        # Refuse a formally equilibrated but out-of-scope elastic extension.
        request = last["children"][0]["request"].model_dump()
        for p in request["prescribed"]:
            p["value_m"] *= 1000
        rejected = False
        try:
            solve_displacement(request, folder / "outside-strain", executable=binary)
        except NativeCheckError as exc:
            failed = json.loads(
                (exc.directory / "result.json").read_text(encoding="utf-8")
            )
            rejected = (
                failed["maximum_principal_strain"] > 0.01
                and not failed["strain_envelope_passed"]
            )
            report["strain_rejection_directory"] = str(exc.directory)
        checks = dict(
            poisson_xyz_reaction_relative=max(axis_errors),
            axial_reaction_relative=max(errors),
            energy_work_relative=max(work_errors),
            force_displacement_duality_relative=max(duality),
            bond_force_relative=max(bond_errors),
            refinement_increases_elements=len(cases[1][0].mesh.tetrahedra)
            > len(cases[0][0].mesh.tetrahedra),
            excessive_strain_rejected=rejected,
        )
        passed = (
            all(
                checks[k] < 2e-5
                for k in (
                    "axial_reaction_relative",
                    "energy_work_relative",
                    "force_displacement_duality_relative",
                    "bond_force_relative",
                    "poisson_xyz_reaction_relative",
                )
            )
            and checks["refinement_increases_elements"]
            and rejected
        )
        report.update(
            passed=passed,
            status="benchmarks_passed" if passed else "benchmarks_failed",
            checks=checks,
            launch_directory=str(last["directory"]),
        )
        return folder, report
    except Exception as exc:
        report["error"] = str(exc)
        raise
    finally:
        (folder / "acceptance.json").write_text(
            json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8"
        )
