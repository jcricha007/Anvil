"""Axial and transverse static screening on a WILLOW motor shaft."""
import argparse
import hashlib
import json
import math
from pathlib import Path

import numpy as np

from .calculix import solve_solid
from .engineering_runs import new_run, seal_run
from .models import Material
from .solid_archives import read_solid_run
from .solid_meshing import mesh_solid
from .solids import (SolidCase, SolidGeometry, SolidMesh, SolidSurfaceLoad,
                     SolidSupport, applied_forces)


def read_transfer(folder):
    folder = Path(folder)
    manifest = json.loads((folder/"transfer.json").read_bytes())
    if (manifest.get("schema_version") != 1 or manifest.get("component") != "Motor_shaft"
            or manifest.get("units") != "mm" or manifest.get("flow_axis") != "-Z"):
        raise ValueError("Select a single WILLOW Motor_shaft transfer in mm.")
    data = {}
    for filename in ("design.json", "anvil.json", "component.step"):
        path = folder/filename
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 64*1024**2:
            raise ValueError("Invalid transfer file.")
        data[filename] = path.read_bytes()
        if hashlib.sha256(data[filename]).hexdigest() != manifest["sha256"][filename]:
            raise ValueError(f"Transfer digest mismatch for {filename}")
    if manifest["design_revision"] != "sha256:" + manifest["sha256"]["design.json"]:
        raise ValueError("Wrong WILLOW design revision.")
    recipe = SolidGeometry.model_validate_json(data["anvil.json"])
    if recipe.shape != "step" or recipe.step_units != "mm":
        raise ValueError("Expected a millimetre STEP recipe.")
    return manifest, recipe


def shaft_case(mesh, material, force):
    if len(force) != 3 or not all(math.isfinite(v) for v in force) or not any(force):
        raise ValueError("Supply a finite nonzero tip force vector in N.")
    points = np.asarray(mesh.nodes)
    if np.ptp(points, axis=0).argmax() != 2:
        raise ValueError("Expected a shaft along the WILLOW Z axis.")
    for face, z in (("zmin", points[:,2].min()), ("zmax", points[:,2].max())):
        ids = list(mesh.region_nodes(face))
        if len(ids) < 3 or np.max(np.abs(points[ids,2]-z)) > 1e-8:
            raise ValueError("Missing or nonplanar shaft end face.")
    # Bending of a slender shaft amplifies printed displacement roundoff in
    # local gradients. Preserve both raw strain discrepancies and interval checks.
    mesh = mesh.model_copy(update={"provenance": dict(mesh.provenance,
        displacement_verification="calculix-dat-rounding-intervals")})
    case = SolidCase(name="WILLOW shaft end load", mesh=mesh, material=material,
                     supports=[SolidSupport(node=i) for i in sorted(mesh.region_nodes("zmin"))],
                     surface_loads=[SolidSurfaceLoad(region="zmax", total_force_n=force)])
    if not np.allclose(applied_forces(case).sum(axis=0), force, rtol=1e-8, atol=1e-10):
        raise ValueError("Distributed end force failed the resultant check.")
    return case


def study(folder, output, *, material, force, ratio=1.3, tolerance=.02, executable=None):
    manifest, recipe = read_transfer(folder)
    if not 1.1 <= ratio <= 2 or not 0 < tolerance < 1:
        raise ValueError("Check refinement ratio and relative tolerance.")
    work = new_run(recipe, output, "willow-shaft")
    report = dict(kind="willow_shaft", passed=False, levels=[], transfer=manifest,
                  material=material.model_dump(), tip_force_n=list(force), ratio=ratio, tolerance=tolerance,
                  assumption="Fixed rear end. Distributed load on front end. Static displacement only.")
    try:
        previous = None
        for level in range(3):
            size = recipe.mesh_size_m/ratio**level
            request = SolidGeometry.model_validate(dict(recipe.model_dump(), mesh_size_m=size))
            mesh_dir = mesh_solid(request, work/"meshes", step_file=Path(folder)/"component.step",
                                  expected_cad_sha256=manifest["sha256"]["component.step"])
            mesh = SolidMesh.model_validate_json((mesh_dir/"mesh.json").read_bytes())
            case = shaft_case(mesh, material, force)
            run = solve_solid(case, work/"solutions", executable=executable)
            result = read_solid_run(run)["result"]
            if not result["passed"]:
                raise ValueError("ANVIL verification failed.")
            # Work-conjugate mean displacement along the applied force.
            response = float(np.sum(applied_forces(case)*np.asarray(result["displacement_m"]))/math.hypot(*force))
            if not math.isfinite(response) or response <= 0:
                raise ValueError("Invalid end displacement.")
            change = None if previous is None else abs(response-previous)/response
            report["levels"].append(dict(mesh_size_m=size, elements=len(mesh.tetrahedra),
                nodes=len(mesh.nodes), response_m=response, change_relative=change,
                checks=result["checks"], precision=result["precision_diagnostics"],
                solution=run.relative_to(work).as_posix()))
            previous = response
        report["passed"] = all(r["change_relative"] <= tolerance for r in report["levels"][1:])
    except Exception as exc:
        report["error"] = str(exc)
        raise
    finally:
        seal_run(work, report)
    return work, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("transfer", type=Path)
    parser.add_argument("--output", type=Path, default=Path("runs"))
    parser.add_argument("--force-n", type=float, nargs=3, required=True, metavar=("FX","FY","FZ"))
    parser.add_argument("--young-pa", type=float, required=True)
    parser.add_argument("--poisson", type=float, required=True)
    parser.add_argument("--ratio", type=float, default=1.3)
    parser.add_argument("--tolerance", type=float, default=.02)
    parser.add_argument("--executable")
    args = parser.parse_args()
    material = Material(young_modulus_pa=args.young_pa, poisson_ratio=args.poisson)
    work, report = study(args.transfer, args.output, material=material, force=args.force_n,
                         ratio=args.ratio, tolerance=args.tolerance, executable=args.executable)
    print(work)
    print(json.dumps(report["levels"], indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
