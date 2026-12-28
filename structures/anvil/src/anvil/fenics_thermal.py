"""Optional real FEniCSx TRI3 steady-conduction backend and solver-free audit.

No FEniCSx import occurs in the host. Runs use an explicitly selected Python.
Supported: isotropic constant conductivity/source, prescribed nodal temperature,
natural insulated remaining boundaries. No thermal expansion or transient solve.
"""
import argparse
import json
import math
import os
import re
import shutil
import sys
from pathlib import Path, PurePosixPath
import numpy as np
from .beam_archives import _bytes, _same
from .thermal import validated_thermal
from .models import CaseError
from .io import case_digest, read_utf8_text
from .engineering_runs import new_run, seal_run
from .coupling import _paired, runtime_python
from .mystran_native import _hash, MAX_FILE_BYTES, MAX_WORK_BYTES, NativeCheckError

VERSION = "0.11.0"
TOLERANCE = 1e-8


def validated_case(request):
    c = validated_thermal(request)
    if c.mechanical:
        raise CaseError("FEniCSx conduction does not implement thermal expansion.")
    return c


def audit_result(request, native):
    c = validated_case(request)
    if (native.get("backend") != "fenicsx" or native.get("version") != VERSION
            or native.get("mpi_size") != 1 or type(native.get("converged_reason")) is not int
            or native["converged_reason"] <= 0):
        raise CaseError("Missing qualified FEniCSx/PETSc completion evidence.")
    temperatures = np.asarray(native.get("temperature_k"), float)
    if temperatures.shape != (len(c.mesh.nodes),) or not np.isfinite(temperatures).all() or np.any(temperatures < 0):
        raise CaseError("Invalid native temperature field.")
    nodes = np.asarray(c.mesh.nodes)
    residual = np.zeros(len(nodes))
    load_scale = np.zeros(len(nodes))
    fluxes = []
    generated = 0.0
    for tri in c.mesh.triangles:
        ids = list(tri)
        xy = nodes[ids]
        matrix = np.column_stack([np.ones(3), xy])
        area = np.linalg.det(matrix) / 2
        gradients = np.linalg.inv(matrix)[1:, :]
        stiffness = c.conductivity_w_mk * c.thickness_m * area * gradients.T @ gradients
        if not np.isfinite(stiffness).all() or not np.any(stiffness):
            raise CaseError("Conduction coefficients underflow/overflow the qualified numeric range.")
        source = c.heat_source_w_m3 * c.thickness_m * area / 3
        element = stiffness @ temperatures[ids]
        residual[ids] += element - source
        load_scale[ids] += np.abs(stiffness) @ np.abs(temperatures[ids]) + abs(source)
        generated += 3 * source
        fluxes.append((-c.conductivity_w_mk * gradients @ temperatures[ids]).tolist())
    prescribed = {}
    for condition in c.temperatures:
        ids = c.mesh.node_regions[condition.region] if condition.region_kind == "nodes" else {
            n for edge in c.mesh.edge_regions[condition.region] for n in edge}
        for node in ids:
            prescribed[node] = condition.temperature_k
    free = sorted(set(range(len(nodes))) - prescribed.keys())
    if not np.isfinite(residual).all() or not np.isfinite(load_scale).all() or not math.isfinite(generated):
        raise CaseError("Conduction equation audit exceeds the qualified numeric range.")
    # Dimensionless backward error; never normalize tiny physical loads by an
    # arbitrary absolute floor, which would certify incorrect low-conductivity fields.
    ratios = []
    for i in free:
        if load_scale[i] == 0:
            ratios.append(0.0 if residual[i] == 0 else float("inf"))
        else:
            ratios.append(float(abs(residual[i]) / load_scale[i]))
    scale = max(float(load_scale.sum()), abs(generated))
    if not math.isfinite(scale) or not np.isfinite(fluxes).all():
        raise CaseError("Conduction audit exceeds the qualified numeric range.")
    balance = abs(float(sum(residual[i] for i in prescribed)) + generated)
    balance_relative = balance / scale if scale else (0.0 if balance == 0 else float("inf"))
    checks = {
        "free_equilibrium_relative": max(ratios, default=0.0),
        "prescribed_temperature_relative": max(abs(temperatures[i] - t) for i, t in prescribed.items()) / max(max(prescribed.values()), 1.0),
        "heat_balance_relative": balance_relative,
    }
    return {"kind": "fenics_conduction_result", "request_sha256": case_digest(c),
        "passed": all(v <= TOLERANCE for v in checks.values()), "checks": checks,
        "temperature_k": temperatures.tolist(), "element_heat_flux_w_m2": fluxes,
        "prescribed_heat_input_w": {str(i): float(residual[i]) for i in prescribed},
        "generated_heat_w": generated,
        "scope": "steady_isotropic_tri3_conduction_single_rank",
        "warnings": ["No transient, nonlinear, radiation, convection or mechanical response.",
                     "Discrete equation checks are not continuum mesh-convergence qualification."]}


def solve_fenics_thermal(request, output="runs", *, python=None, timeout_s=120):
    c = validated_case(request)
    if not math.isfinite(timeout_s) or not 1 <= timeout_s <= 600:
        raise CaseError("Timeout must be 1..600 seconds.")
    executable = runtime_python(python or os.environ.get("ANVIL_FENICS_PYTHON") or sys.executable)
    folder = new_run(c, output, "fenics-conduction")
    worker = folder / "worker.py"
    shutil.copyfile(Path(__file__).with_name("fenics_thermal_worker.py"), worker)
    report = {"kind": "fenics_conduction_run", "passed": False, "status": "failed",
        "request_sha256": case_digest(c), "backend_version": VERSION,
        "native_solver_executed": False, "native_solver_completed": False,
        "worker_sha256": _hash(worker), "python_sha256": _hash(executable)}
    try:
        _paired([("solve", [str(executable), str(worker)])], folder, timeout_s,
                on_start=lambda name: report.update(native_solver_executed=True))
        report["native_solver_completed"] = True
        native = json.loads((folder / "native-result.json").read_text())
        result = audit_result(c, native)
        (folder / "result.json").write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
        report.update(passed=result["passed"], checks=result["checks"],
                      status="checks_passed" if result["passed"] else "checks_failed")
        if not result["passed"]:
            raise CaseError("FEniCSx discrete conduction checks failed.")
        return folder, report
    except Exception as exc:
        report["error"] = str(exc)
        raise NativeCheckError(str(exc), folder) from exc
    finally:
        seal_run(folder, report)


def inspect_fenics_thermal(directory):
    root = Path(directory)
    if root.is_symlink():
        raise CaseError("Linked conduction archive.")
    report = json.loads(_bytes(root / "run.json", 128 * 1024))
    if (report.get("kind") != "fenics_conduction_run" or report.get("passed") is not True
            or report.get("native_solver_completed") is not True
            or report.get("native_solver_executed") is not True
            or report.get("backend_version") != VERSION or report.get("status") != "checks_passed"
            or report.get("oversize_artifacts") != []):
        raise CaseError("Select a passing native conduction archive.")
    files = report.get("files", {})
    if not isinstance(files, dict) or not {"request.json", "native-result.json", "result.json", "worker.py"} <= files.keys() or len(files) > 32:
        raise CaseError("Incomplete conduction inventory.")
    total = 0
    for name, digest in files.items():
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", name):
            raise CaseError("Unsafe conduction archive path.")
        path = root / name
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_FILE_BYTES:
            raise CaseError("Unsafe/oversized conduction artifact.")
        total += path.stat().st_size
        if total > MAX_WORK_BYTES or _hash(path) != digest:
            raise CaseError("Conduction checksum/size mismatch.")
    c = validated_case(json.loads((root / "request.json").read_text()))
    if case_digest(c) != report.get("request_sha256") or _hash(root / "worker.py") != report.get("worker_sha256"):
        raise CaseError("Conduction request/source mismatch.")
    computed = audit_result(c, json.loads((root / "native-result.json").read_text()))
    if (not _same(computed, json.loads((root / "result.json").read_text()), absolute=1e-10)
            or not computed["passed"]
            or not _same(computed["checks"], report.get("checks"), absolute=1e-10)):
        raise CaseError("Conduction results do not reproduce.")
    return {"report": report, "result": computed}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="command", required=True)
    solve = subs.add_parser("solve")
    solve.add_argument("request", type=Path)
    solve.add_argument("--python", type=Path)
    solve.add_argument("--output", type=Path, default=Path("runs"))
    solve.add_argument("--timeout", type=float, default=120)
    inspect = subs.add_parser("inspect")
    inspect.add_argument("directory", type=Path)
    args = parser.parse_args(argv)
    if args.command == "inspect":
        print(json.dumps(inspect_fenics_thermal(args.directory), indent=2))
    else:
        folder, report = solve_fenics_thermal(json.loads(read_utf8_text(args.request)),
            args.output, python=args.python, timeout_s=args.timeout)
        print(json.dumps({"directory": str(folder), "report": report}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
