"""Bounded MYSTRAN 19 execution shared by native solves and reference checks."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import time
from uuid import uuid4

import numpy as np

from .io import case_digest, write_json_record
from .models import AnalysisCase, AnalysisResult, CaseError, SolveError
from .mystran import export_mystran
from .service import solve_case

SUPPORTED_VERSION = "19.0.0"
WINDOWS_RELEASE_SHA256 = "0180714701e387a735682cdcc7c90c2d9c76a199769440f36052672fd8722e68"
CHECK_TOLERANCE = 1e-5  # Upstream PCH prints only seven significant figures.
# Full-airframe C3D10 Gauss-point output can exceed 64 MiB. Retain a bounded
# per-file allowance while keeping the aggregate native workspace at 512 MiB.
MAX_FILE_BYTES = 128*1024*1024
MAX_WORK_BYTES = 512*1024*1024


@dataclass
class NativeCheck:
    directory: Path
    report: dict
    result: AnalysisResult | None = None


class NativeCheckError(SolveError):
    """Native solve or comparison failure; diagnostics remain in directory."""

    def __init__(self, message, directory):
        self.directory = Path(directory)
        super().__init__(f"{message} Diagnostics: {self.directory}")


def _hash(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _executable(path):
    selected = path if path is not None else os.environ.get("ANVIL_MYSTRAN_EXECUTABLE")
    if not selected:
        raise CaseError("Select MYSTRAN with --executable or ANVIL_MYSTRAN_EXECUTABLE.")
    executable = Path(selected).expanduser().resolve(strict=True)
    if not executable.is_file() or (os.name == "nt" and executable.suffix.lower() != ".exe"):
        raise CaseError("MYSTRAN executable must be a regular native executable file.")
    if os.name != "nt" and not os.access(executable, os.X_OK):
        raise CaseError("MYSTRAN executable does not have execute permission.")
    return executable


def _execute(argv, cwd, timeout_s, label, *, on_start=None, solver_name="MYSTRAN", allowed_exit_codes=(0,), cancel_event=None, env_overrides=None):
    """No shell, no interactive input; bound time, logs and work-file growth."""
    env = {k: v for k, v in os.environ.items() if k.lower() != "mystran_directory"}
    # Do not inherit a user's MYSTRAN.INI or DEFDIR from another installation.
    env.update(MYSTRAN_directory=str(cwd), OMP_NUM_THREADS="1", MKL_NUM_THREADS="1")
    if env_overrides:
        env.update(env_overrides)
    started = time.monotonic()
    if cancel_event is not None and cancel_event.is_set():
        raise SolveError(f"{solver_name} {label} cancelled.")
    with (cwd/f"{label}.stdout.log").open("wb") as out, (cwd/f"{label}.stderr.log").open("wb") as err:
        with subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                              stdout=out, stderr=err, shell=False) as process:
            if on_start is not None:
                on_start()
            try:
                while True:
                    if cancel_event is not None and cancel_event.is_set():
                        raise SolveError(f"{solver_name} {label} cancelled.")
                    files = [p for p in cwd.rglob("*") if p.is_file()]
                    sizes = []
                    for path in files:
                        try:
                            sizes.append(path.stat().st_size)
                        except FileNotFoundError:
                            pass  # MYSTRAN deletes intermediate link files during execution.
                    if any(s > MAX_FILE_BYTES for s in sizes) or sum(sizes) > MAX_WORK_BYTES:
                        raise SolveError(f"{solver_name} output exceeded the configured size limit.")
                    code = process.poll()
                    if code is not None:
                        if code not in allowed_exit_codes:
                            raise SolveError(f"{solver_name} {label} exited with status {code}.")
                        return
                    if time.monotonic() - started > timeout_s:
                        raise SolveError(f"{solver_name} {label} timed out after {timeout_s:g} seconds.")
                    time.sleep(0.05)
            except BaseException:
                if process.poll() is None:
                    process.kill()
                process.wait()
                raise


def _text(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_FILE_BYTES:
        raise SolveError(f"Expected a regular output file within size limit: {path.name}")
    try:
        return path.read_text(encoding="ascii")
    except UnicodeDecodeError as exc:
        raise SolveError(f"MYSTRAN {path.name} is not ASCII output.") from exc


def _output(directory, name):
    paths = [p for p in directory.iterdir() if p.name.lower() == name.lower()]
    if len(paths) != 1:
        raise SolveError(f"Expected exactly one MYSTRAN {name} output file.")
    return paths[0]


def read_nodal_punch(path: str | Path, node_count: int) -> dict:
    """Strict subset of 19.0.0 WRITE_GRD_PCH_OUTPUTS (static subcase 1).

    Each grid has a two-line record of six ES18.6 values; trailing I8 sequence
    fields are not numbers in the result vector. Both requested sections must
    contain every exported grid exactly once. Other output sections are ignored.
    """
    if type(node_count) is not int or not 3 <= node_count <= 20000:
        raise CaseError("PCH node count must match a supported ANVIL mesh.")
    rows = _text(Path(path)).splitlines()
    sections, current, real, subcase = {}, None, False, False
    index = 0
    names = {"$DISPLACEMENT OUTPUT": "displacement_6dof", "$SPCF OUTPUT": "spc_force_6dof"}
    while index < len(rows):
        line = rows[index]
        index += 1
        if line.startswith("$TITLE"):
            current = None
        match = next((key for header, key in names.items() if line.startswith(header)), None)
        if match:
            if match in sections:
                raise SolveError("Duplicate MYSTRAN nodal output section.")
            sections[match] = {}
            current, real, subcase = match, False, False
            continue
        if current is None:
            continue
        if line.startswith("$"):
            if line.startswith("$REAL OUTPUT"):
                real = True
            elif line.startswith("$SUBCASE ID"):
                found = re.match(r"\$SUBCASE ID\s*=\s*(\d+)\s+\d+\s*$", line)
                if not found or int(found[1]) != 1 or subcase:
                    raise SolveError("MYSTRAN nodal reader supports only static subcase 1.")
                subcase = True
            elif any(word in line for word in ("EIGEN", "COMPLEX", "FREQUENCY")):
                raise SolveError("Unsupported nonstatic MYSTRAN nodal output.")
            continue
        if not line.strip():
            continue
        if not real or not subcase or index >= len(rows):
            raise SolveError("Incomplete MYSTRAN nodal section header or grid record.")
        continuation = rows[index]
        index += 1
        try:
            if (len(line) != 80 or len(continuation) != 80 or line[10:17] != " "*7 or
                    line[17] != "G" or continuation[:18] != "-CONT-" + " "*12):
                raise ValueError("Unsupported grid record format")
            int(line[72:80]); int(continuation[72:80])
            grid = int(line[:10])
            values = [float(row[j:j+18].replace("D", "E"))
                      for row in (line, continuation) for j in (18, 36, 54)]
            if not all(math.isfinite(v) for v in values):
                raise ValueError("Nonfinite nodal result")
            if not 1 <= grid <= node_count or grid in sections[current]:
                raise ValueError("Unknown or duplicate grid ID")
        except ValueError as exc:
            raise SolveError(f"Invalid MYSTRAN nodal PCH record: {exc}") from exc
        sections[current][grid] = values
    if set(sections) != set(names.values()) or any(len(v) != node_count for v in sections.values()):
        raise SolveError("MYSTRAN PCH must contain complete displacement and SPCF data for every grid.")
    return {key: [grids[i] for i in range(1, node_count+1)] for key, grids in sections.items()}


def read_nodal_f06(path: str | Path, node_count: int) -> dict:
    """Read retained MYSTRAN 19 printed nodal tables in basic frame, subcase 1.

    Upstream WRITE_GRD_PRT_OUTPUTS writes 7X,I8,1X,I8,6A14. Zero SPC
    rows may be suppressed by WRITE_OGEL, so only that table is sparse.
    The runner must still compare all reactions and check global equilibrium.
    """
    if type(node_count) is not int or not 3 <= node_count <= 20000:
        raise CaseError("F06 node count must match a supported ANVIL mesh.")
    return _parse_nodal_f06(_text(Path(path)), node_count)


def _parse_nodal_f06(text, node_count):
    """Parse a verified ASCII payload without reopening its source file."""
    if type(node_count) is not int or not 3 <= node_count <= 20000:
        raise CaseError("F06 node count must match a supported ANVIL mesh.")
    if "* * * END OF JOB * * *" not in text:
        raise SolveError("F06 nodal reader requires a completed report.")
    names = {"DISPLACEMENTS": "displacement_6dof", "SPCFORCES": "spc_force_6dof"}
    sections, headers, current, subcase = {}, set(), None, None
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("OUTPUT FOR SUBCASE"):
            match = re.fullmatch(r"OUTPUT FOR SUBCASE\s+(\d+)", stripped)
            if not match or int(match[1]) != 1:
                raise SolveError("F06 nodal reader supports only static subcase 1.")
            subcase, current = 1, None
            continue
        if stripped.startswith("OUTPUT FOR EIGENVECTOR"):
            raise SolveError("Unsupported eigenvector F06 output.")
        compact = "".join(line.split())
        if compact in names:
            current = names[compact]
            if subcase != 1 or current in sections:
                raise SolveError("Missing subcase context or duplicate F06 nodal table.")
            sections[current] = {}
            continue
        if current is None:
            continue
        if compact == "GRIDCOORDT1T2T3R1R2R3":
            headers.add(current)
            continue
        if "-------------" in line or "END OF JOB" in line:
            current = None
            continue
        # Headers and prose are ignored; grid rows must match the source layout.
        numeric_id = re.fullmatch(r"[+-]?\d+", line[7:15].strip()) if len(line) >= 15 else None
        candidate = line.startswith(" "*7) and (len(line) == 108 or numeric_id)
        if not candidate:
            continue
        try:
            if current not in headers or len(line) != 108 or line[15] != " ":
                raise ValueError("Incomplete F06 grid record or header")
            grid, coordinate = int(line[7:15]), int(line[16:24])
            values = [float(line[j:j+14].replace("D", "E")) for j in range(24, 108, 14)]
            if coordinate != 0:
                raise ValueError("Only the exported basic coordinate frame is supported")
            if not all(math.isfinite(v) for v in values):
                raise ValueError("Nonfinite nodal result")
            if not 1 <= grid <= node_count or grid in sections[current]:
                raise ValueError("Unknown or duplicate grid ID")
        except ValueError as exc:
            raise SolveError(f"Invalid MYSTRAN nodal F06 record: {exc}") from exc
        sections[current][grid] = values
    if set(sections) != set(names.values()) or headers != set(names.values()):
        raise SolveError("F06 must contain displacement and SPC force table headers.")
    if len(sections["displacement_6dof"]) != node_count:
        raise SolveError("F06 displacement table must contain every grid.")
    return {key: [grids.get(i, [0.]*6) for i in range(1, node_count+1)] for key, grids in sections.items()}


def _loads(case):
    components = defaultdict(lambda: [[], []])
    for load in case.loads:
        components[load.node][0].append(load.fx_n)
        components[load.node][1].append(load.fy_n)
    force = np.zeros((len(case.nodes), 2))
    try:
        for node, values in components.items():
            force[node] = [math.fsum(v) for v in values]
    except (ValueError, OverflowError) as exc:
        raise CaseError("Nodal force accumulation overflowed.") from exc
    if not np.isfinite(force).all() or not np.any(force):
        raise CaseError("Native acceptance currently requires finite, nonzero resultant nodal loading.")
    return force


def _compare(case, data, reference, force):
    displacement, reaction = np.asarray(data["displacement_6dof"]), np.asarray(data["spc_force_6dof"])
    xy = np.asarray(case.nodes)
    length = float(np.ptp(xy, axis=0).max())
    tiny = np.finfo(float).tiny
    u_ref = np.asarray(reference.displacement_m) if reference is not None else displacement[:, :2]
    r_ref = np.asarray(reference.reaction_n) if reference is not None else reaction[:, :2]
    u_scale = max(float(np.max(np.abs(u_ref))), tiny)
    f_scale = max(float(np.linalg.norm(force, axis=1).sum()), tiny)
    fixed = np.zeros_like(force, dtype=bool)
    for c in case.constraints:
        fixed[c.node] |= (c.ux, c.uy)
    total = reaction[:, :2] + force
    centered = xy - xy.mean(axis=0)
    work_energy = float(.5*np.sum(displacement[:, :2]*force))
    checks = {
        "force_balance_relative": float(np.linalg.norm(total.sum(axis=0))/f_scale),
        "moment_balance_relative": float(abs(np.sum(centered[:, 0]*total[:, 1] - centered[:, 1]*total[:, 0]))/(length*f_scale)),
        "fixed_displacement_relative": float(np.max(np.abs(displacement[:, :2][fixed]), initial=0)/u_scale),
        "free_spc_force_relative": float(np.max(np.abs(reaction[:, :2][~fixed]), initial=0)/f_scale),
        "out_of_plane_displacement_relative": float(np.max(np.abs(displacement[:, 2]))/u_scale),
        "rotational_displacement_relative": float(np.max(np.abs(displacement[:, 3:]))*length/u_scale),
        "out_of_plane_force_relative": float(np.max(np.abs(reaction[:, 2]))/f_scale),
        "rotational_reaction_relative": float(np.max(np.abs(reaction[:, 3:]))/(length*f_scale)),
    }
    if reference is not None:
        checks.update(displacement_relative=float(np.max(np.abs(displacement[:, :2]-u_ref))/u_scale),
                      reaction_relative=float(np.max(np.abs(reaction[:, :2]-r_ref))/f_scale),
                      external_work_energy_relative=float(abs(work_energy-reference.strain_energy_j)/max(abs(reference.strain_energy_j), tiny)))
    if not all(math.isfinite(v) for v in [*checks.values(), work_energy]):
        raise SolveError("Native comparison produced nonfinite metrics.")
    return checks, work_energy


def check_mystran(case: AnalysisCase, root: str | Path, *, executable=None,
                  timeout_s: float = 120, mesh_project=None, include_elements: bool = False) -> NativeCheck:
    """Run explicit MYSTRAN 19 binary and compare nodal output with SolidsPy.

    A passing report is a per-case acceptance check, not a certified solve
    backend. include_elements adds strict fiber parsing and a gated review run. Malformed/failed runs raise NativeCheckError with retained artifacts.
    Numerical disagreement returns a report with passed=False (CLI exits 2).
    """
    case = AnalysisCase.model_validate(case.model_dump())
    if not math.isfinite(timeout_s) or not 0 < timeout_s <= 3600:
        raise CaseError("MYSTRAN timeout must be finite, positive and at most 3600 seconds.")
    if type(include_elements) is not bool:
        raise CaseError("include_elements must be a boolean.")
    executable = _executable(executable)
    _loads(case)
    reference = solve_case(case)
    return _run_mystran(case, root, executable=executable, timeout_s=timeout_s,
                        mesh_project=mesh_project, include_elements=include_elements, reference=reference)


def solve_mystran(case: AnalysisCase, root: str | Path = "runs", *, executable=None,
                  timeout_s: float = 120) -> AnalysisResult:
    """Solve using native fields and physical checks; never call a reference solver."""
    run = _run_mystran(case, root, executable=executable, timeout_s=timeout_s, include_elements=True)
    if not run.report["passed"] or run.result is None:
        failed = {**{k: v for k, v in run.report.get("checks", {}).items() if v > CHECK_TOLERANCE},
                  **{k: v for k, v in run.report.get("element_checks", {}).items()
                     if v > run.report["element_tolerance_relative"]}}
        detail = ", ".join(f"{k}={v:.6g}" for k, v in failed.items())
        raise NativeCheckError(f"Native solution failed physical consistency checks: {detail}", run.directory)
    return run.result


def _run_mystran(case, root, *, executable=None, timeout_s=120, mesh_project=None,
                  include_elements=False, reference=None):
    from . import __version__
    case = AnalysisCase.model_validate(case.model_dump())
    if not math.isfinite(timeout_s) or not 0 < timeout_s <= 3600:
        raise CaseError("MYSTRAN timeout must be finite, positive and at most 3600 seconds.")
    if type(include_elements) is not bool:
        raise CaseError("include_elements must be a boolean.")
    binary = _executable(executable)
    force = _loads(case)
    if mesh_project is not None:
        from .regions import build_region_case, MeshProject
        mesh_project = MeshProject.model_validate(mesh_project.model_dump())
        if case_digest(build_region_case(mesh_project)) != case_digest(case):
            raise CaseError("Mesh project assignments do not match the case being checked.")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    prefix = "mystran-check" if reference is not None else "mystran-solve"
    folder = (Path(root)/f"{prefix}-{stamp}-{uuid4().hex[:8]}").resolve()
    folder.mkdir(parents=True, exist_ok=False)
    binary_hash = _hash(binary)
    report = {"schema_version": "1.0", "kind": "mystran_element_check" if include_elements else "mystran_nodal_check", "status": "failed",
              "passed": False, "application_version": __version__, "case_sha256": case_digest(case),
              "created_utc": stamp, "executable": str(binary), "executable_sha256": binary_hash,
              "official_windows_release_match": binary_hash == WINDOWS_RELEASE_SHA256,
              "supported_version": SUPPORTED_VERSION, "native_solver_attempted": False,
              "native_solver_executed": False, "native_solver_completed": False,
              "tolerance_relative": CHECK_TOLERANCE, "timeout_s": timeout_s,
              "scope": "nodal_and_tri3_fiber_fields" if include_elements else "nodal_displacement_and_spc_force_only", "files": {}}
    if reference is None:
        report.update(kind="mystran_solve", scope="native_tri3_membrane_physical_checks")
    result = None
    try:
        inputs = export_mystran(case, folder/"inputs", mesh_project=mesh_project)
        work = folder/"native"
        work.mkdir()
        (work/"model.bdf").write_bytes((inputs/"model.bdf").read_bytes())
        if reference is not None:
            write_json_record(reference, folder/"reference-result.json")
        _execute([str(binary), "--version"], work, min(timeout_s, 10), "version")
        version_text = _text(work/"version.stdout.log")
        version = re.search(r"\bMYSTRAN\s+Version\s+(\d+\.\d+\.\d+)\b", version_text, re.IGNORECASE)
        if not version or version[1] != SUPPORTED_VERSION:
            raise SolveError(f"Native reader supports MYSTRAN {SUPPORTED_VERSION}; version probe did not match.")
        report["native_version"] = version[1]
        report["native_solver_attempted"] = True
        _execute([str(binary), "model.bdf"], work, timeout_s, "solve",
                 on_start=lambda: report.update(native_solver_executed=True))
        report["native_process_exit_code"] = 0
        f06 = _text(_output(work, "model.f06"))
        console = _text(work/"solve.stdout.log") + _text(work/"solve.stderr.log")
        err_paths = [p for p in work.iterdir() if p.name.lower() == "model.err"]
        if len(err_paths) > 1:
            raise SolveError("Ambiguous MYSTRAN ERR output.")
        diagnostics = f06 + console + (_text(err_paths[0]) if err_paths else "")
        if ("* * * END OF JOB * * *" not in f06 or
                re.search(r"\*ERROR\b|PROCESSING TERMINATED|\b[1-9]\d*\s+FATAL MESSAGE", diagnostics, re.IGNORECASE)):
            raise SolveError("MYSTRAN did not complete normally or reported fatal diagnostics.")
        if _hash(binary) != report["executable_sha256"]:
            raise SolveError("MYSTRAN executable changed during the check.")
        data = read_nodal_f06(_output(work, "model.f06"), len(case.nodes))
        report["nodal_source"] = "F06"
        punches = [p for p in work.iterdir() if p.name.lower() == "model.pch"]
        if len(punches) > 1:
            raise SolveError("Ambiguous MYSTRAN PCH output.")
        if punches:
            punched = read_nodal_punch(punches[0], len(case.nodes))
            for field in data:
                if not np.allclose(punched[field], data[field], rtol=2e-6, atol=0):
                    raise SolveError("F06 and retained PCH nodal outputs disagree.")
        report["native_solver_completed"] = True
        checks, energy = _compare(case, data, reference, force)
        nodal_passed = all(v <= CHECK_TOLERANCE for v in checks.values())
        report.update(checks=checks, external_work_energy_j=energy,
                      passed=nodal_passed if not include_elements else False,
                      native_warning_lines=[l.strip() for l in diagnostics.splitlines() if "*WARNING" in l][:100])
        report["status"] = "nodal_check_passed" if report["passed"] else "comparison_failed"
        (folder/"native-nodal.json").write_text(json.dumps({"case_sha256": case_digest(case), **data}, indent=2, allow_nan=False)+"\n", encoding="utf-8")
        if include_elements:
            from .mystran_elements import ELEMENT_TOLERANCE, read_element_f06, recover_element_result
            from .io import export_run
            fields = read_element_f06(_output(work, "model.f06"), len(case.triangles))
            rounding = {}
            result, element_checks = recover_element_result(case, data, fields, reference,
                                                             rounding_diagnostics=rounding)
            report["rounding_diagnostics"] = rounding
            report["element_checks"] = element_checks
            report["element_tolerance_relative"] = ELEMENT_TOLERANCE
            report["passed"] = nodal_passed and all(v <= ELEMENT_TOLERANCE for v in element_checks.values())
            report["status"] = "element_check_passed" if report["passed"] else "comparison_failed"
            (folder/"native-elements.json").write_text(json.dumps({"case_sha256": case_digest(case),
                "coordinates": "global_XY", "strain_shear": "engineering_gamma_xy",
                "element_stress_pa": result.element_stress_pa, "element_strain": result.element_strain,
                "element_von_mises_pa": result.element_von_mises_pa,
                "integrated_strain_energy_j": result.strain_energy_j, **fields}, indent=2, allow_nan=False)+"\n", encoding="utf-8")
            if reference is None and not report["passed"]:
                report["status"] = "physical_checks_failed"
            if report["passed"] and reference is None:
                report["status"] = "solve_passed"
                result.warnings.extend(report["native_warning_lines"])
                result.warnings.append(f"Native solver diagnostics: {folder}")
                write_json_record(result, folder/"native-result.json")
            if report["passed"] and reference is not None:
                review = export_run(case, result, folder/"review-runs", mesh_project=mesh_project)
                report["review_run_directory"] = review.relative_to(folder).as_posix()

    except (OSError, ValueError, SolveError) as exc:
        report.update(error=str(exc), passed=False, status="failed")
        raise NativeCheckError(str(exc), folder) from exc
    finally:
        artifacts = [p for p in sorted(folder.rglob("*")) if p.is_file() and not p.is_symlink()]
        report["files"] = {p.relative_to(folder).as_posix(): _hash(p)
                           for p in artifacts if p.stat().st_size <= MAX_FILE_BYTES}
        report["oversize_artifacts"] = [p.relative_to(folder).as_posix() for p in artifacts
                                       if p.stat().st_size > MAX_FILE_BYTES]
        (folder/"native-check.json").write_text(json.dumps(report, indent=2, allow_nan=False)+"\n", encoding="utf-8")
    return NativeCheck(folder, report, result if report["passed"] else None)
