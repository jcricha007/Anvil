"""Qualify realized face refinement and structural response on the same box."""

import json
import numpy as np
from .calculix import calculix_executable
from .engineering_runs import new_run
from .io import case_digest, read_utf8_text
from .mesh_refinement import RefinedBoxGeometry, face_spacing, read_refined_mesh
from .models import Material
from .solid_meshing import mesh_solid
from .solids import SolidMesh, solid_preset
from .structural_projects import StructuralProject, project_from_case
from .structural_project_runs import run_structural_project, read_structural_project_run


def reference_project(mesh, target):
    case = solid_preset(mesh, "tension", 1600.0)
    case.material = Material(
        name="Axial reference", young_modulus_pa=120e9, poisson_ratio=0.3
    )
    template = project_from_case(case).model_dump(mode="json")
    force = template["cases"][0]
    force["name"] = "Force"
    template["cases"].append(
        dict(
            name="Mixed",
            boundaries=[
                *force["boundaries"],
                dict(
                    name="Actuator",
                    selection="xmax",
                    displacement_m=[target, None, None],
                ),
            ],
            loads=[dict(selection="xmax", total_force_n=[200.0, 0.0, 0.0])],
        )
    )
    return StructuralProject.model_validate(template)


def refinement_acceptance(root="runs", *, executable=None):
    recipe = RefinedBoxGeometry(
        length_m=0.12,
        width_m=0.04,
        height_m=0.04,
        mesh_size_m=0.018,
        region="xmin",
        fine_size_m=0.006,
        transition_m=0.04,
    )
    folder = new_run(recipe, root, "refinement-acceptance")
    report = dict(directory=str(folder), status="failed", passed=False, levels=[])
    try:
        binary = calculix_executable(executable)
        records = {}
        hashes = set()
        errors = []
        force = 1600.0
        area = recipe.width_m * recipe.height_m
        target = force * recipe.length_m / (120e9 * area)
        energy = 0.5 * force * target
        for region in ("uniform", "xmin", "xmax"):
            selected = (
                recipe.base_geometry()
                if region == "uniform"
                else RefinedBoxGeometry.model_validate(
                    dict(recipe.model_dump(), region=region)
                )
            )
            path = mesh_solid(selected, folder / "meshes")
            if region == "uniform":
                mesh = SolidMesh.model_validate_json(read_utf8_text(path / "mesh.json"))
                faces = face_spacing(mesh, recipe)
            else:
                mesh, evidence = read_refined_mesh(path, expected=selected)
                faces = evidence["faces"]
            project = reference_project(mesh, target)
            run = run_structural_project(
                project, folder / "projects", executable=binary
            )
            loaded = read_structural_project_run(run)
            if loaded["project"] != project:
                raise ValueError(
                    "Replayed case differs from the mesh submitted for solving."
                )
            hashes.add(case_digest(mesh))
            records[region] = faces
            level = dict(
                region=region,
                mesh=str(path),
                project=str(run),
                elements=len(mesh.tetrahedra),
                faces=faces,
                responses=[],
            )
            for row, child in zip(loaded["result"]["rows"], loaded["children"]):
                r = child["result"]
                right = mesh.region_nodes("xmax")
                dx = np.asarray(r["displacement_m"])[right, 0]
                errors.extend(
                    [
                        float(np.max(np.abs(dx / target - 1))),
                        abs(r["strain_energy_j"] / energy - 1),
                        float(
                            np.max(
                                np.abs(
                                    np.asarray(r["ip_von_mises_pa"]) / (force / area)
                                    - 1
                                )
                            )
                        ),
                    ]
                )
                if row["case"] == "Mixed":
                    reaction = next(
                        b for b in row["boundaries"] if b["name"] == "Actuator"
                    )["reaction_n"][0]
                    errors.append(abs(reaction / (force - 200.0) - 1))
                level["responses"].append(
                    dict(
                        case=row["case"],
                        tip_displacement_m=float(dx.mean()),
                        strain_energy_j=r["strain_energy_j"],
                        max_ip_von_mises_pa=row["max_ip_von_mises_pa"],
                    )
                )
            report["levels"].append(level)
            if region == "xmin":
                report["launch_mesh"] = str(path)
        ratios = {}
        for face, other in [("xmin", "xmax"), ("xmax", "xmin")]:
            values = records[face]
            ratios[face] = dict(
                near_to_opposite=values[face]["median_facet_area_m2"]
                / values[other]["median_facet_area_m2"],
                near_to_uniform=values[face]["median_facet_area_m2"]
                / records["uniform"][face]["median_facet_area_m2"],
                far_to_uniform=values[other]["median_facet_area_m2"]
                / records["uniform"][other]["median_facet_area_m2"],
            )
        passed = (
            len(hashes) == 3
            and max(errors) < 2e-5
            and all(
                m["near_to_opposite"] < 0.65
                and m["near_to_uniform"] < 0.65
                and m["far_to_uniform"] > 0.65
                for m in ratios.values()
            )
        )
        report.update(
            passed=passed,
            status="benchmarks_passed" if passed else "benchmarks_failed",
            face_area_ratios=ratios,
            max_response_relative_error=max(errors),
            tip_reference_m=target,
            energy_reference_j=energy,
        )
        return report
    except Exception as exc:
        report["error"] = str(exc)
        raise
    finally:
        (folder / "acceptance.json").write_text(
            json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8"
        )
