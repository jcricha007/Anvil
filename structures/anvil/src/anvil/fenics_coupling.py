"""Bounded real preCICE/FEniCSx steady 1D thermal-domain coupling benchmark.

This qualifies two PDE participants, not CFD/structural FSI or transient physics.
"""
import json
import math
import os
import re
import shutil
import sys
from pathlib import Path, PurePosixPath
from typing import Literal
import numpy as np
from pydantic import Field, FiniteFloat, StrictInt, model_validator
from .models import Record, CaseError
from .io import case_digest
from .engineering_runs import new_run, seal_run
from .coupling import _paired, runtime_python
from .beam_archives import _bytes, _same
from .mystran_native import _hash, MAX_FILE_BYTES, MAX_WORK_BYTES, NativeCheckError

TOLERANCE = 2e-7


class ThermalPairReference(Record):
    kind: Literal["fenics_precice_thermal_reference"] = "fenics_precice_thermal_reference"
    left_length_m: FiniteFloat = Field(default=1.0, ge=0.01, le=100)
    right_length_m: FiniteFloat = Field(default=1.0, ge=0.01, le=100)
    left_conductivity_w_mk: FiniteFloat = Field(default=10.0, ge=1e-3, le=1e6)
    right_conductivity_w_mk: FiniteFloat = Field(default=20.0, ge=1e-3, le=1e6)
    left_temperature_k: FiniteFloat = Field(default=300.0, ge=1, le=10000)
    right_temperature_k: FiniteFloat = Field(default=400.0, ge=1, le=10000)
    cells: StrictInt = Field(default=8, ge=2, le=128)
    windows: StrictInt = Field(default=3, ge=2, le=20)
    time_window_s: FiniteFloat = Field(default=0.1, ge=1e-6, le=10)

    @model_validator(mode="after")
    def bounded_fixed_point(self):
        ratio = (self.left_conductivity_w_mk / self.left_length_m) / (self.right_conductivity_w_mk / self.right_length_m)
        if not 0.05 <= ratio <= 0.8:
            raise ValueError("Unrelaxed thermal reference requires left/right conductance ratio 0.05..0.8.")
        if abs(self.left_temperature_k - self.right_temperature_k) < 1:
            raise ValueError("Thermal reference requires at least 1 K temperature difference.")
        return self


def expected_pair(request):
    c = ThermalPairReference.model_validate(request)
    flux = (c.left_temperature_k - c.right_temperature_k) / (c.left_length_m / c.left_conductivity_w_mk + c.right_length_m / c.right_conductivity_w_mk)
    return c.left_temperature_k - flux * c.left_length_m / c.left_conductivity_w_mk, flux


def thermal_pair_configuration(request):
    c = ThermalPairReference.model_validate(request)
    return f'''<?xml version="1.0" encoding="UTF-8"?>
<precice-configuration>
  <data:scalar name="Temperature"/>
  <data:scalar name="HeatFlux"/>
  <mesh name="Dirichlet-Mesh" dimensions="2"><use-data name="Temperature"/><use-data name="HeatFlux"/></mesh>
  <mesh name="Neumann-Mesh" dimensions="2"><use-data name="Temperature"/><use-data name="HeatFlux"/></mesh>
  <participant name="Dirichlet">
    <provide-mesh name="Dirichlet-Mesh"/>
    <receive-mesh name="Neumann-Mesh" from="Neumann"/>
    <write-data name="HeatFlux" mesh="Dirichlet-Mesh"/>
    <read-data name="Temperature" mesh="Dirichlet-Mesh"/>
    <mapping:nearest-neighbor direction="write" from="Dirichlet-Mesh" to="Neumann-Mesh" constraint="consistent"/>
    <mapping:nearest-neighbor direction="read" from="Neumann-Mesh" to="Dirichlet-Mesh" constraint="consistent"/>
  </participant>
  <participant name="Neumann">
    <provide-mesh name="Neumann-Mesh"/>
    <read-data name="HeatFlux" mesh="Neumann-Mesh"/>
    <write-data name="Temperature" mesh="Neumann-Mesh"/>
  </participant>
  <m2n:sockets acceptor="Dirichlet" connector="Neumann" exchange-directory="exchange"/>
  <coupling-scheme:serial-implicit>
    <participants first="Dirichlet" second="Neumann"/>
    <time-window-size value="{c.time_window_s:.12g}"/>
    <max-time value="{c.time_window_s*c.windows:.12g}"/>
    <max-iterations value="200"/>
    <relative-convergence-measure data="Temperature" mesh="Neumann-Mesh" limit="1e-12"/>
    <exchange data="HeatFlux" mesh="Neumann-Mesh" from="Dirichlet" to="Neumann" initialize="true"/>
    <exchange data="Temperature" mesh="Neumann-Mesh" from="Neumann" to="Dirichlet" initialize="true"/>
  </coupling-scheme:serial-implicit>
</precice-configuration>
'''


def audit_thermal_pair(request, left, right):
    c = ThermalPairReference.model_validate(request)
    temperature, flux = expected_pair(c)
    delta = abs(c.left_temperature_k - c.right_temperature_k)
    checks = {}
    for name, data, start, length, conductivity, initial in [
        ("Dirichlet", left, 0.0, c.left_length_m, c.left_conductivity_w_mk, c.left_temperature_k),
        ("Neumann", right, c.left_length_m, c.right_length_m, c.right_conductivity_w_mk, temperature),
    ]:
        if (data.get("participant") != name or data.get("finalized") is not True
                or data.get("core_version") != "3.4.0" or data.get("bindings_version") != "3.4.0"
                or data.get("fenics_version") != "0.11.0"
                or data.get("checkpoints", 0) < c.windows or data.get("rollbacks", 0) < 1):
            raise CaseError("Missing qualified thermal participant lifecycle evidence.")
        x = np.asarray(data.get("positions_m"), dtype=float)
        if x.shape != (c.cells + 1,) or not np.allclose(x, np.linspace(start, start+length, c.cells+1), rtol=0, atol=1e-11*max(1,length)):
            raise CaseError("Thermal participant coordinates do not bind.")
        history = data.get("history", [])
        if len(history) != c.windows:
            raise CaseError("Missing accepted thermal windows.")
        expected = initial - flux * (x-start) / conductivity
        max_field = max_flux = max_interface = 0.0
        for i, row in enumerate(history, 1):
            field = np.asarray(row["temperature_k"], dtype=float)
            if (field.shape != expected.shape or not np.isfinite(field).all()
                    or not math.isfinite(row["heat_flux_w_m2"])
                    or not math.isfinite(row["interface_temperature_k"])
                    or not math.isclose(row["time_s"], i*c.time_window_s, rel_tol=1e-10, abs_tol=1e-12)):
                raise CaseError("Invalid accepted thermal field/time.")
            max_field = max(max_field, float(np.max(np.abs(field-expected))) / delta)
            max_flux = max(max_flux, abs(row["heat_flux_w_m2"]-flux) / abs(flux))
            max_interface = max(max_interface, abs(row["interface_temperature_k"]-temperature) / delta)
        checks[name+"_field_relative"] = max_field
        checks[name+"_flux_relative"] = max_flux
        checks[name+"_interface_relative"] = max_interface
    checks["interface_temperature_continuity_relative"] = max(abs(a["interface_temperature_k"]-b["interface_temperature_k"])/delta for a,b in zip(left["history"],right["history"]))
    checks["interface_flux_continuity_relative"] = max(abs(a["heat_flux_w_m2"]-b["heat_flux_w_m2"])/abs(flux) for a,b in zip(left["history"],right["history"]))
    return {"kind": "fenics_precice_thermal_result", "passed": all(v <= TOLERANCE for v in checks.values()),
        "request_sha256": case_digest(c), "checks": checks, "expected_interface_temperature_k": temperature,
        "expected_heat_flux_w_m2": flux, "accepted_windows": c.windows,
        "scope": "steady_1d_fenics_conduction_two_native_participants",
        "warnings": ["Pseudo-time windows repeat steady PDE solves; this is not transient conduction.",
                     "A matching one-point interface per unit area does not qualify CFD/FE FSI or nonmatching surface mapping."]}


def run_thermal_pair(request=None, output="runs", *, python=None, timeout_s=180):
    c = ThermalPairReference.model_validate(request or {})
    if not math.isfinite(timeout_s) or not 1 <= timeout_s <= 600:
        raise CaseError("Thermal pair timeout must be 1..600 seconds.")
    executable = runtime_python(python or os.environ.get("ANVIL_FENICS_PYTHON") or sys.executable)
    folder = new_run(c, output, "fenics-precice")
    for name in ["fenics_coupling_participant.py", "coupling_participant.py"]:
        shutil.copyfile(Path(__file__).with_name(name), folder/name)
    (folder/"precice-config.xml").write_text(thermal_pair_configuration(c))
    (folder/"exchange").mkdir()
    report = {"kind": "fenics_precice_thermal_run", "passed": False, "status": "failed",
        "request_sha256": case_digest(c), "native_participants_executed": False,
        "worker_sha256": _hash(folder/"fenics_coupling_participant.py"),
        "runtime_probe_sha256": _hash(folder/"coupling_participant.py"),
        "python_sha256": _hash(executable), "tolerance_relative": TOLERANCE, "started_participants": []}
    try:
        def started(name):
            report["started_participants"].append(name)
            report["native_participants_executed"] = len(report["started_participants"]) == 2
        _paired([(name,[str(executable),"-B",str(folder/"fenics_coupling_participant.py"),name])
                 for name in ["Dirichlet","Neumann"]],folder,timeout_s,on_start=started)
        result = audit_thermal_pair(c, json.loads(_bytes(folder/"Dirichlet.json")), json.loads(_bytes(folder/"Neumann.json")))
        (folder/"result.json").write_text(json.dumps(result,indent=2,allow_nan=False)+"\n")
        report.update(passed=result["passed"],checks=result["checks"],status="checks_passed" if result["passed"] else "checks_failed")
        if not result["passed"]:
            raise CaseError("Coupled native thermal reference checks failed.")
        return folder,report
    except Exception as exc:
        report["error"]=str(exc)
        raise NativeCheckError(str(exc),folder) from exc
    finally:
        seal_run(folder,report)


def inspect_thermal_pair(directory):
    root = Path(directory)
    report = json.loads(_bytes(root/"run.json",128*1024))
    if (root.is_symlink() or report.get("kind") != "fenics_precice_thermal_run" or report.get("passed") is not True
            or report.get("status") != "checks_passed" or report.get("native_participants_executed") is not True
            or report.get("tolerance_relative") != TOLERANCE or report.get("oversize_artifacts") != []):
        raise CaseError("Select a passing coupled thermal archive.")
    files=report.get("files",{})
    required={"request.json","result.json","Dirichlet.json","Neumann.json","precice-config.xml","fenics_coupling_participant.py","coupling_participant.py"}
    if not isinstance(files,dict) or not required <= files.keys() or len(files)>64:
        raise CaseError("Incomplete coupled thermal archive.")
    total=0
    for name,digest in files.items():
        parts = PurePosixPath(name).parts
        if name != "/".join(parts) or not 1 <= len(parts) <= 5 or any(not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", part) for part in parts):
            raise CaseError("Unsafe thermal archive path.")
        path = root
        for part in parts:
            path = path / part
            if path.is_symlink():
                raise CaseError("Linked thermal archive artifact.")
        if path.is_symlink() or not path.is_file() or path.stat().st_size>MAX_FILE_BYTES:
            raise CaseError("Unsafe thermal archive artifact.")
        total+=path.stat().st_size
        if total>MAX_WORK_BYTES or _hash(path)!=digest:
            raise CaseError("Thermal archive checksum/size mismatch.")
    c=ThermalPairReference.model_validate_json(_bytes(root/"request.json"))
    if (case_digest(c)!=report.get("request_sha256") or (root/"precice-config.xml").read_text()!=thermal_pair_configuration(c)
            or _hash(root/"fenics_coupling_participant.py")!=report.get("worker_sha256")
            or _hash(root/"coupling_participant.py")!=report.get("runtime_probe_sha256")):
        raise CaseError("Coupled thermal request/source mismatch.")
    result=audit_thermal_pair(c,json.loads(_bytes(root/"Dirichlet.json")),json.loads(_bytes(root/"Neumann.json")))
    if (not result["passed"] or not _same(result,json.loads(_bytes(root/"result.json")),absolute=1e-10)
            or not _same(result["checks"],report.get("checks"),absolute=1e-10)):
        raise CaseError("Coupled thermal results do not reproduce.")
    return {"report":report,"result":result}
