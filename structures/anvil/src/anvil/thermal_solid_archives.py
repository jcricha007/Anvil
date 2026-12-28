"""Bounded native thermal replay, snapshot-bound exports and explicit SI fields."""

from pathlib import Path, PurePosixPath
import csv
import hashlib
import json
import re
import shutil
from uuid import uuid4
import numpy as np
from .beam_archives import _bytes, _json, _same
from .models import CaseError
from .io import case_digest
from .thermal_solids import SolidThermalCase
from .thermal import ELMER_VERSION, ELMER_SOURCE_COMMIT
from .thermal_solid_native import elmer_solid_input_files, read_solid_temperature, check_thermal_log
from .thermal_solid_results import thermal_solid_result
from .nonlinear_archives import _outside
from .mystran_native import MAX_WORK_BYTES


def _same_recovered_flux(stored, result, case):
    """Allow Float64 evaluation roundoff in the recovered gradient only.

    A near-zero transverse component can cancel terms many orders larger than
    its final value. Scale the vector's absolute allowance by its largest sum
    of absolute gradient operands from verified native temperature, never by
    values supplied in result.json. The shared Jacobian inverse couples XYZ,
    so a component's cancellation alone cannot set its roundoff scale.
    64 eps covers roundoff in the ten-node dot product and gradient evaluation;
    the existing 1e-12 floor and 1e-9 scalar relative comparison are retained.
    This allowance is not a physical heat-balance or solver acceptance limit.
    """
    from .solids import GAUSS, gradients

    expected = result["ip_heat_flux_w_m2"]
    if not isinstance(stored, list) or len(stored) != len(expected):
        return False
    x = np.asarray(case.mesh.nodes)
    temperature = np.asarray(result["temperature_k"])
    for e, (saved_element, reference_element) in enumerate(zip(stored, expected)):
        if not isinstance(saved_element, list) or len(saved_element) != len(GAUSS):
            return False
        nodes = list(case.mesh.tetrahedra[e])
        delta = abs(temperature[nodes]-temperature[nodes[0]])
        k = case.bodies[result["element_body_index"][e]].conductivity_w_mk
        for saved, reference, point in zip(saved_element, reference_element, GAUSS):
            if not isinstance(saved, list) or len(saved) != 3:
                return False
            _, gradient, _ = gradients(x[nodes], point)
            roundoff = 64*np.finfo(float).eps*k*float(np.max(abs(gradient).T @ delta))
            if not np.isfinite(roundoff) or not _same(saved, reference, absolute=max(1e-12, roundoff)):
                return False
    return True


def _same_thermal_fields(stored, result, case):
    if not isinstance(stored, dict) or stored.keys() != result.keys():
        return False
    flux = "ip_heat_flux_w_m2"
    return (all(_same(stored[k], result[k], absolute=1e-12) for k in result if k != flux)
            and _same_recovered_flux(stored[flux], result, case))


def read_thermal_solid_run(directory):
    root = Path(directory)
    if root.is_symlink() or not root.is_dir():
        raise CaseError("Select a regular thermal solid archive directory.")
    root = root.resolve()
    report = _json(_bytes(root/"run.json", 128*1024), "run.json")
    required_values = dict(schema_version="1.0", kind="steady_thermal_solid_run", backend="elmer",
        backend_version=ELMER_VERSION, source_commit=ELMER_SOURCE_COMMIT, status="heat_checks_passed",
        passed=True, native_solver_executed=True, native_solver_completed=True, oversize_artifacts=[])
    if (any(report.get(k) != v for k,v in required_values.items()) or "error" in report
            or report.get("native_work_skipped_artifacts", []) != []
            or not re.fullmatch(r"[0-9a-f]{64}", str(report.get("executable_sha256", "")))):
        raise CaseError("Only complete, heat-checked Elmer 26.2 thermal solids can be reopened.")
    files = report.get("files")
    required = {"request.json", "result.json", "native/case.sif", "native/version.stdout.log",
                "native/solve.stdout.log", "native/solve.stderr.log"}
    if not isinstance(files, dict) or not required <= files.keys() or len(files) > 64:
        raise CaseError("Incomplete thermal solid archive inventory.")
    size, actual = 0, set()
    for p in root.rglob("*"):
        if p.is_symlink():
            raise CaseError("Linked thermal solid archive artifact.")
        if p.is_file() and p != root/"run.json":
            actual.add(p.relative_to(root).as_posix())
    if actual != files.keys():
        raise CaseError("Thermal solid inventory must cover every artifact.")
    for name, digest in files.items():
        parts = PurePosixPath(name).parts
        if (name != "/".join(parts) or not 1 <= len(parts) <= 3
                or any(not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", p) for p in parts)
                or not re.fullmatch(r"[0-9a-f]{64}", str(digest))):
            raise CaseError("Unsafe thermal solid archive path/hash.")
        raw = _bytes(root/name)
        size += len(raw)
        if size > MAX_WORK_BYTES or hashlib.sha256(raw).hexdigest() != digest:
            raise CaseError("Thermal solid archive checksum/size mismatch.")
    case = SolidThermalCase.model_validate_json(_bytes(root/"request.json"))
    if report.get("request_sha256") != case_digest(case):
        raise CaseError("Thermal request digest mismatch.")
    for name, content in elmer_solid_input_files(case).items():
        full = "native/"+name
        if full not in files or _bytes(root/full) != content.encode("ascii"):
            raise CaseError("Thermal material/mesh/boundary input binding mismatch.")
    if not re.search(r"Version:\s*26\.2(?:\D|$)", _bytes(root/"native/version.stdout.log").decode("ascii"), re.I):
        raise CaseError("Thermal native version mismatch.")
    log = (_bytes(root/"native/solve.stdout.log")+_bytes(root/"native/solve.stderr.log")).decode("utf-8")
    check_thermal_log(log)
    output = report.get("temperature_file")
    if not isinstance(output, str) or output not in files or not output.startswith("native/") or [name for name in files if name.endswith(".vtu")] != [output]:
        raise CaseError("Expected exactly one inventoried native thermal VTU.")
    result = thermal_solid_result(case, read_solid_temperature(root/output, case.mesh))
    stored = _json(_bytes(root/"result.json"), "result.json")
    if not result["passed"]:
        raise CaseError("Native thermal output fails the independently recomputed physical checks.")
    if not _same_thermal_fields(stored, result, case):
        raise CaseError("Thermal fields do not reproduce from native output.")
    if (not _same(report.get("checks"), result["checks"], absolute=1e-12)
            or not _same(report.get("check_limits"), result["check_limits"], absolute=1e-12)):
        raise CaseError("Thermal check report does not reproduce from native output.")
    return dict(directory=root, case=case, result=result, report=report)


def checked_thermal_snapshot(directory, expected_report=None):
    loaded = read_thermal_solid_run(directory)
    if expected_report is not None and expected_report != loaded["report"]:
        raise CaseError("Thermal solid archive changed since review; reopen it.")
    return loaded


def export_thermal_solid_csv(directory, output, *, expected_report=None):
    loaded = checked_thermal_snapshot(directory, expected_report)
    c, r = loaded["case"], loaded["result"]
    parent = _outside(directory, output)
    parent.mkdir(parents=True, exist_ok=True)
    stage = parent/(".thermal-csv-"+uuid4().hex)
    stage.mkdir()
    try:
        with (stage/"nodes.csv").open("w",newline="",encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["node_zero_based","x_m","y_m","z_m","temperature_k","prescribed_temperature_heat_into_solid_w"])
            for i,x in enumerate(c.mesh.nodes):
                w.writerow([i,*x,r["temperature_k"][i],r["prescribed_temperature_heat_into_solid_w"][i]])
        with (stage/"integration-points.csv").open("w",newline="",encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["body","element_zero_based","gauss_point_one_based","x_m","y_m","z_m","temperature_k",
                        "recovered_qx_w_m2","recovered_qy_w_m2","recovered_qz_w_m2"])
            for e, values in enumerate(r["ip_heat_flux_w_m2"]):
                for q, flux in enumerate(values):
                    w.writerow([c.bodies[r["element_body_index"][e]].name,e,q+1,*r["ip_position_m"][e][q],r["ip_temperature_k"][e][q],*flux])
        with (stage/"interface-node-heat.csv").open("w",newline="",encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["interface","body_a","body_b","node_zero_based","heat_into_a_w","heat_into_b_w"])
            for b in r["interfaces"]:
                for n,a,z in zip(b["nodes"],b["node_heat_into_a_w"],b["node_heat_into_b_w"]):
                    w.writerow([b["name"],b["body_a"],b["body_b"],n,a,z])
        summary = {k:r[k] for k in ["request_sha256","checks","check_limits","bodies","boundaries","warnings",
                    "generated_heat_w","natural_boundary_heat_into_solid_w","prescribed_temperature_heat_total_w"]}
        summary["interfaces"] = [{k:v for k,v in b.items() if k not in {"nodes","node_heat_into_a_w","node_heat_into_b_w"}} for b in r["interfaces"]]
        (stage/"summary.json").write_text(json.dumps(summary,indent=2,allow_nan=False)+"\n",encoding="utf-8")
        target = parent/("thermal-csv-"+uuid4().hex[:12])
        stage.rename(target)
        return target
    finally:
        if stage.exists():
            shutil.rmtree(stage)


def export_thermal_solid_vtu(directory, output, *, expected_report=None):
    from .solid_viewer import solid_grid

    loaded = checked_thermal_snapshot(directory, expected_report)
    path = _outside(directory, output)
    if path.suffix.lower() != ".vtu" or path.exists():
        raise CaseError("Choose a new .vtu file outside the immutable thermal archive.")
    c,r = loaded["case"], loaded["result"]
    grid = solid_grid(c)
    grid.point_data["temperature_k"] = r["temperature_k"]
    grid.point_data["prescribed_temperature_heat_into_solid_w"] = r["prescribed_temperature_heat_into_solid_w"]
    grid.cell_data["body_index_zero_based"] = r["element_body_index"]
    grid.cell_data["recovered_ip_heat_flux_w_m2_xyz"] = np.asarray(r["ip_heat_flux_w_m2"]).reshape(-1,12)
    grid.cell_data["conductivity_w_mk"] = [c.bodies[i].conductivity_w_mk for i in r["element_body_index"]]
    grid.field_data["body_names"] = [b.name for b in c.bodies]
    grid.field_data["request_sha256"] = [r["request_sha256"]]
    path.parent.mkdir(parents=True,exist_ok=True)
    stage = path.with_name(".thermal-"+uuid4().hex+".vtu")
    try:
        grid.save(stage)
        stage.replace(path)
    finally:
        stage.unlink(missing_ok=True)
    return path
