"""Pinned Elmer 26.2 input/output and bounded native steady 3D execution."""

from pathlib import Path
import json
import os
import re
import xml.etree.ElementTree as ET
import numpy as np
from .thermal_solids import SolidThermalCase
from .thermal_solid_results import thermal_solid_result
from .thermal import ELMER_VERSION, ELMER_SOURCE_COMMIT
from .solids import FACES
from .assemblies import assembly_topology
from .models import CaseError, SolveError
from .io import case_digest
from .engineering_runs import new_run, seal_run
from .native_workspace import native_workspace
from . import mystran_native as native


def elmer_executable(selected=None):
    selected = selected or os.environ.get("ANVIL_ELMER_EXECUTABLE")
    if not selected:
        raise CaseError("Select ElmerSolver 26.2 with --executable or ANVIL_ELMER_EXECUTABLE.")
    binary = Path(selected).expanduser().resolve(strict=True)
    if (not binary.is_file() or (os.name == "nt" and binary.suffix.lower() != ".exe")
            or (os.name != "nt" and not os.access(binary, os.X_OK))):
        raise CaseError("Select the ElmerSolver executable, not its installation folder.")
    return binary


def elmer_environment(binary, *, windows=None):
    """Select DLLs/solver modules from the chosen Windows installation only
    for the child process, without changing the desktop's global environment.
    """
    if windows is None:
        windows = os.name == "nt"
    if windows and binary.parent.name.lower() == "bin":
        root = binary.parent.parent
        return dict(ELMER_HOME=str(root), PATH=str(root/"bin")+";"+str(root/"lib")+";"+os.environ.get("PATH", ""))
    return {}


def thermal_mesh_files(c):
    owners = assembly_topology(c)["owners"]
    t = np.asarray(c.mesh.tetrahedra)
    faces = {}
    for e, row in enumerate(t):
        for f, local in enumerate(FACES, 1):
            faces.setdefault(tuple(sorted(row[list(local[:3])])), []).append((e, f))
    exterior = sorted(pairs[0] for pairs in faces.values() if len(pairs) == 1)
    tags = {tuple(pair): i for i, bc in enumerate(c.boundaries, 1) for pair in c.mesh.face_regions[bc.region]}
    files = {
        "mesh/mesh.nodes": "".join(f"{i} -1 " + " ".join(f"{v:.17g}" for v in row)+"\n" for i, row in enumerate(c.mesh.nodes, 1)),
        "mesh/mesh.elements": "".join(f"{e+1} {owners[e]+1} 510 " + " ".join(str(n+1) for n in row)+"\n" for e, row in enumerate(t)),
        "mesh/mesh.boundary": "".join(f"{i} {tags.get((e,f), len(c.boundaries)+1)} {e+1} 0 306 "
            + " ".join(str(t[e,n]+1) for n in FACES[f-1])+"\n" for i, (e,f) in enumerate(exterior, 1)),
        "mesh/mesh.header": f"{len(c.mesh.nodes)} {len(t)} {len(exterior)}\n2\n510 {len(t)}\n306 {len(exterior)}\n",
    }
    return files


def elmer_solid_input_files(request):
    c = SolidThermalCase.validated(request)
    files = thermal_mesh_files(c)
    text = '''Header
  CHECK KEYWORDS Warn
  Mesh DB "." "mesh"
End
Simulation
  Coordinate System = Cartesian 3D
  Simulation Type = Steady State
  Steady State Max Iterations = 1
  Output Intervals = 1
End
Equation 1
  Active Solvers(2) = 1 2
End
Solver 1
  Equation = "Heat Equation"
  Procedure = "HeatSolve" "HeatSolver"
  Variable = "Temperature"
  Variable DOFs = 1
  Linear System Solver = Iterative
  Linear System Iterative Method = BiCGStab
  Linear System Preconditioning = ILU0
  Linear System Max Iterations = 10000
  Linear System Convergence Tolerance = 1.0e-12
  Linear System Abort Not Converged = Logical True
  Nonlinear System Max Iterations = 1
End
Solver 2
  Equation = ResultOutput
  Exec Solver = After Simulation
  Procedure = "ResultOutputSolve" "ResultOutputSolver"
  Output File Name = "solution"
  Vtu Format = Logical True
  Binary Output = Logical True
  Single Precision = Logical False
  Save Bulk Only = Logical True
  Scalar Field 1 = "Temperature"
End
'''
    for i, body in enumerate(c.bodies, 1):
        text += f'''Body {i}
  Target Bodies(1) = {i}
  Equation = 1
  Material = {i}
  Body Force = {i}
End
Material {i}
  Density = Real 1
  Heat Conductivity = Real {body.conductivity_w_mk:.17g}
End
Body Force {i}
  Volumetric Heat Source = Real {body.heat_source_w_m3:.17g}
End
'''
    for i, bc in enumerate(c.boundaries, 1):
        if bc.kind == "temperature":
            value = f"Temperature = Real {bc.temperature_k:.17g}"
        elif bc.kind == "heat_flux":
            value = f"Heat Flux BC = Logical True\n  Heat Flux = Real {bc.inward_flux_w_m2:.17g}"
        else:
            value = (f"Heat Flux BC = Logical True\n  Heat Transfer Coefficient = Real {bc.coefficient_w_m2k:.17g}\n"
                     f"  External Temperature = Real {bc.ambient_temperature_k:.17g}")
        text += f"Boundary Condition {i}\n  Target Boundaries(1) = {i}\n  {value}\nEnd\n"
    files["case.sif"] = text
    return files


def write_input(request, folder):
    for name, content in elmer_solid_input_files(request).items():
        path = Path(folder)/name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode("ascii"))


def read_solid_temperature(path, mesh):
    """Bind serial VTU nodes and complete high-order topology to the case.

    Elmer's ASCII writer truncates to eight significant digits even with
    Single Precision=False. Native runs therefore use uncompressed raw Float64
    blocks; parsing stays bounded and does not require VTK or a desktop.
    """
    from .beam_archives import _bytes
    from scipy.spatial import cKDTree

    raw = _bytes(Path(path))
    appended = None
    marker = re.search(rb'<AppendedData\s+encoding="raw">\s*_', raw)
    if marker:
        end = raw.rfind(b"</AppendedData>")
        if end < marker.end():
            raise SolveError("Truncated thermal VTU binary payload.")
        appended = raw[marker.end():end]
        raw = raw[:marker.start()] + raw[end+len(b"</AppendedData>"):]
    if b"<!DOCTYPE" in raw.upper():
        raise SolveError("Unsafe thermal VTU XML.")
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise SolveError("Invalid thermal VTU XML.") from exc
    if (root.tag != "VTKFile" or root.get("type") != "UnstructuredGrid"
            or root.get("compressor") or root.get("header_type", "UInt32") != "UInt32"
            or root.get("byte_order") not in {"LittleEndian", "BigEndian"}):
        raise SolveError("Unsupported thermal VTU encoding.")
    endian = "<" if root.get("byte_order") == "LittleEndian" else ">"
    blocks = {}
    if appended is not None:
        cursor = 0
        for a in sorted(root.findall(".//DataArray"), key=lambda a: int(a.get("offset", -1))):
            if a.get("format") != "appended" or int(a.get("offset", -1)) != cursor or cursor+4 > len(appended):
                raise SolveError("Invalid thermal VTU binary offset.")
            size = int(np.frombuffer(appended[cursor:cursor+4], dtype=endian+"u4")[0])
            dtype = {"Float64": "f8", "Int32": "i4"}.get(a.get("type"))
            if dtype is None or size % np.dtype(dtype).itemsize or cursor+4+size > len(appended):
                raise SolveError("Invalid thermal VTU binary block.")
            blocks[id(a)] = np.frombuffer(appended[cursor+4:cursor+4+size], dtype=endian+dtype).copy()
            cursor += 4+size
        if appended[cursor:].strip():
            raise SolveError("Unaccounted thermal VTU binary data.")
    pieces = root.findall("./UnstructuredGrid/Piece")
    if len(pieces) != 1:
        raise SolveError("Expected one serial thermal VTU piece.")
    p = pieces[0]

    def array(element):
        if element is None:
            raise SolveError("Missing thermal VTU array.")
        if appended is not None:
            values = blocks[id(element)]
        else:
            if element.get("format", element.get("FORMAT", "ascii")).lower() != "ascii":
                raise SolveError("Unsupported thermal VTU array format.")
            try:
                values = np.array([float(v) for v in (element.text or "").split()])
            except ValueError as exc:
                raise SolveError("Invalid thermal VTU number.") from exc
        if not np.isfinite(values).all():
            raise SolveError("Nonfinite thermal VTU array.")
        return values

    nn, ne = len(mesh.nodes), len(mesh.tetrahedra)
    if int(p.get("NumberOfPoints", -1)) != nn or int(p.get("NumberOfCells", -1)) != ne:
        raise SolveError("Thermal VTU counts differ from the case.")
    xyz = array(p.find("./Points/DataArray"))
    if xyz.size != nn*3:
        raise SolveError("Thermal VTU coordinates are incomplete.")
    xyz = xyz.reshape(-1, 3)
    span = float(np.ptp(mesh.nodes, axis=0).max())
    distances, indices = cKDTree(xyz).query(mesh.nodes)
    if len(set(indices.tolist())) != nn or np.max(distances) > span*1e-10:
        raise SolveError("Thermal VTU nodes differ from the case.")
    arrays = {}
    for a in p.findall("./PointData/DataArray"):
        key = a.get("Name", "").lower()
        if key in arrays:
            raise SolveError("Duplicate thermal VTU field.")
        arrays[key] = (array(a), int(a.get("NumberOfComponents", "1")))
    if "temperature" not in arrays or arrays["temperature"][1] != 1 or arrays["temperature"][0].size != nn:
        raise SolveError("Expected one native temperature per node.")
    cells = {}
    for a in p.findall("./Cells/DataArray"):
        key = a.get("Name", "").lower()
        if key in cells:
            raise SolveError("Duplicate thermal VTU topology array.")
        cells[key] = array(a)
    if (not {"connectivity", "offsets", "types"} <= cells.keys()
            or not np.array_equal(cells["offsets"], np.arange(1,ne+1)*10)
            or not np.array_equal(cells["types"], np.full(ne,24))):
        raise SolveError("Thermal VTU must contain the exported quadratic tetrahedra.")
    conn = cells["connectivity"]
    if (conn.size != ne*10 or not np.array_equal(conn, conn.astype(int))
            or np.min(conn) < 0 or np.max(conn) >= nn):
        raise SolveError("Invalid thermal VTU connectivity.")
    mapped = np.argsort(indices)[conn.astype(int)].reshape(-1,10)
    # VTK and Elmer 510 use the same corner/mid-edge ordering. Cell reordering
    # is permitted; local node permutation that changes the element is not.
    if sorted(map(tuple, mapped)) != sorted(map(tuple, mesh.tetrahedra)):
        raise SolveError("Thermal VTU high-order topology differs from the exported mesh.")
    return dict(temperature_k=arrays["temperature"][0][indices].tolist())


def solve_thermal_solid(request, root="runs", *, executable=None, cancel_event=None):
    from . import __version__

    c = SolidThermalCase.validated(request)
    binary = elmer_executable(executable)
    folder = new_run(c, root, "thermal-solid")
    work = folder/"native"
    work.mkdir()
    report = dict(schema_version="1.0", kind="steady_thermal_solid_run", backend="elmer",
        backend_version=ELMER_VERSION, source_commit=ELMER_SOURCE_COMMIT, application_version=__version__,
        request_sha256=case_digest(c), executable_sha256=native._hash(binary), timeout_s=c.timeout_s,
        native_solver_executed=False, native_solver_completed=False, passed=False, status="failed")
    try:
        with native_workspace(work, report, root_env="ANVIL_ELMER_WORK_ROOT",
                              directory_name="anvil-elmer", recursive=True) as execution:
            write_input(c, execution)
            native._execute([str(binary), "--version"], execution, min(c.timeout_s,10), "version",
                solver_name="ElmerSolver", cancel_event=cancel_event, env_overrides=elmer_environment(binary))
            if not re.search(r"Version:\s*26\.2(?:\D|$)", native._text(execution/"version.stdout.log"), re.I):
                raise SolveError("Solid thermal adapter requires ElmerSolver 26.2.")
            native._execute([str(binary), "case.sif"], execution, c.timeout_s, "solve", solver_name="ElmerSolver",
                cancel_event=cancel_event, on_start=lambda: report.update(native_solver_executed=True), env_overrides=elmer_environment(binary))
            log = native._text(execution/"solve.stdout.log") + native._text(execution/"solve.stderr.log")
            check_thermal_log(log)
            if native._hash(binary) != report["executable_sha256"]:
                raise SolveError("Elmer executable changed during the solve.")
        outputs = list(work.rglob("*.vtu"))
        if len(outputs) != 1:
            raise SolveError("Expected one serial steady thermal VTU output.")
        report["native_solver_completed"] = True
        raw = read_solid_temperature(outputs[0], c.mesh)
        result = thermal_solid_result(c, raw)
        (folder/"result.json").write_text(json.dumps(result, indent=2, allow_nan=False)+"\n", encoding="utf-8")
        sizes = [p.stat().st_size for p in folder.rglob("*") if p.is_file()]
        if len(sizes) > 63 or max(sizes) > native.MAX_FILE_BYTES or sum(sizes) > native.MAX_WORK_BYTES:
            raise SolveError("Completed thermal solid archive exceeds the output budget.")
        report.update(checks=result["checks"], check_limits=result["check_limits"],
            passed=result["passed"], status="heat_checks_passed" if result["passed"] else "heat_checks_failed",
            temperature_file=outputs[0].relative_to(folder).as_posix())
        if not result["passed"]:
            raise SolveError("Native temperature failed independent thermal balance checks.")
        return folder
    except Exception as exc:
        report["error"] = str(exc)
        raise native.NativeCheckError(str(exc), folder) from exc
    finally:
        seal_run(folder, report)


def check_thermal_log(log):
    if ("Elmer Solver: ALL DONE" not in log
            or re.search(r"\bFATAL\b|ERROR::|failed to converge|convergence not achieved", log, re.I)):
        raise SolveError("Elmer thermal completion is missing or diagnostics report failure.")


def export_thermal_solid_input(request, root="runs"):
    c = SolidThermalCase.validated(request)
    folder = new_run(c, root, "thermal-solid-input")
    write_input(c, folder/"native")
    seal_run(folder, dict(kind="steady_thermal_solid_input", request_sha256=case_digest(c),
                         status="export_only", passed=False, native_solver_executed=False))
    return folder
