"""Versioned preCICE foundation and bounded two-participant protocol benchmark.

The participants are algebraic compliance/load references, not production FE or
CFD solvers. This qualifies native data exchange and lifecycle, not FSI fidelity.
"""

import json, math, os, re, shutil, subprocess, sys, tempfile, time
from pathlib import Path, PurePosixPath
from typing import Literal
import numpy as np
from pydantic import Field, FiniteFloat, StrictInt, model_validator
from .models import Record, CaseError, SolveError
from .io import case_digest, write_json_record
from .engineering_runs import new_run, seal_run
from .mystran_native import MAX_FILE_BYTES, MAX_WORK_BYTES, _hash, NativeCheckError
from .beam_archives import _bytes, _json, _same

CORE_VERSION = "3.4.0"
BINDINGS_VERSION = "3.4.0"
BENCHMARK_TOLERANCE = 2e-7


class CouplingReference(Record):
    schema_version: Literal["1.0"] = "1.0"
    kind: Literal["precice_compliance_reference"] = "precice_compliance_reference"
    units: Literal["SI"] = "SI"
    structural_stiffness_n_m: FiniteFloat = Field(default=1000.0, gt=0, le=1e12)
    loading_stiffness_n_m: FiniteFloat = Field(default=400.0, gt=0, le=1e12)
    free_displacement_m: FiniteFloat = Field(default=0.01, gt=0, le=1.0)
    time_window_s: FiniteFloat = Field(default=0.1, ge=1e-6, le=10.0)
    windows: StrictInt = Field(default=3, ge=2, le=20)

    @model_validator(mode="after")
    def stable_reference(self):
        if self.loading_stiffness_n_m / self.structural_stiffness_n_m > 0.8:
            raise ValueError(
                "The reference fixed-point map requires loading/structural stiffness <= 0.8."
            )
        return self


def reference_vertices():
    return np.array([[0.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]])


def expected_reference(request):
    x = reference_vertices()
    free = request.free_displacement_m * (1 + 0.25 * x[:, 1] + 0.5 * x[:, 2])
    u = (
        free
        * request.loading_stiffness_n_m
        / (request.structural_stiffness_n_m + request.loading_stiffness_n_m)
    )
    return np.column_stack([u, np.zeros((3, 2))]), np.column_stack(
        [u * request.structural_stiffness_n_m, np.zeros((3, 2))]
    )


def coupling_configuration(request):
    c = CouplingReference.model_validate(request)
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<precice-configuration>
  <log><sink filter="%Severity% &gt; debug" format="%Severity% %Message%" enabled="true"/></log>
  <data:vector name="Force"/>
  <data:vector name="Displacement"/>
  <mesh name="Loading-Mesh" dimensions="3"><use-data name="Force"/><use-data name="Displacement"/></mesh>
  <mesh name="Compliance-Mesh" dimensions="3"><use-data name="Force"/><use-data name="Displacement"/></mesh>
  <participant name="Loading">
    <provide-mesh name="Loading-Mesh"/>
    <receive-mesh name="Compliance-Mesh" from="Compliance"/>
    <write-data name="Force" mesh="Loading-Mesh"/>
    <read-data name="Displacement" mesh="Loading-Mesh"/>
    <mapping:nearest-neighbor direction="write" from="Loading-Mesh" to="Compliance-Mesh" constraint="conservative"/>
    <mapping:nearest-neighbor direction="read" from="Compliance-Mesh" to="Loading-Mesh" constraint="consistent"/>
  </participant>
  <participant name="Compliance">
    <provide-mesh name="Compliance-Mesh"/>
    <read-data name="Force" mesh="Compliance-Mesh"/>
    <write-data name="Displacement" mesh="Compliance-Mesh"/>
  </participant>
  <m2n:sockets acceptor="Loading" connector="Compliance" exchange-directory="exchange"/>
  <coupling-scheme:serial-implicit>
    <participants first="Loading" second="Compliance"/>
    <time-window-size value="{c.time_window_s:.12g}"/>
    <max-time value="{c.time_window_s*c.windows:.12g}"/>
    <max-iterations value="100"/>
    <relative-convergence-measure data="Displacement" mesh="Compliance-Mesh" limit="1e-10"/>
    <exchange data="Force" mesh="Compliance-Mesh" from="Loading" to="Compliance" initialize="true"/>
    <exchange data="Displacement" mesh="Compliance-Mesh" from="Compliance" to="Loading" initialize="true"/>
  </coupling-scheme:serial-implicit>
</precice-configuration>
"""


def runtime_python(selected=None):
    p = (
        Path(selected or os.environ.get("ANVIL_PRECICE_PYTHON") or sys.executable)
        .expanduser()
        .absolute()
    )
    # Validate the target without replacing a venv's interpreter symlink.
    # Executing the resolved base Python would discard that venv's packages.
    p.resolve(strict=True)
    if (
        not p.is_file()
        or (os.name == "nt" and p.suffix.lower() != ".exe")
        or (os.name != "nt" and not os.access(p, os.X_OK))
    ):
        raise CaseError(
            "Select a native Python executable containing the qualified preCICE bindings."
        )
    return p


def runtime_environment():
    env = dict(os.environ)
    env.update(OMP_NUM_THREADS="1", MKL_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
    directory = env.get("ANVIL_PRECICE_LIBRARY_PATH")
    if directory:
        key = (
            "PATH"
            if os.name == "nt"
            else (
                "DYLD_LIBRARY_PATH" if sys.platform == "darwin" else "LD_LIBRARY_PATH"
            )
        )
        env[key] = directory + os.pathsep + env.get(key, "")
    return env


def _paired(argvs, cwd, timeout_s, *, on_start=None):
    """Two independently initialized processes; any failure terminates the peer."""
    processes = []
    streams = []
    start = time.monotonic()
    try:
        for name, argv in argvs:
            out = (cwd / (name + ".stdout.log")).open("wb")
            err = (cwd / (name + ".stderr.log")).open("wb")
            streams.extend([out, err])
            processes.append(
                subprocess.Popen(
                    argv,
                    cwd=cwd,
                    env=runtime_environment(),
                    stdin=subprocess.DEVNULL,
                    stdout=out,
                    stderr=err,
                    shell=False,
                )
            )
            if on_start is not None:
                on_start(name)
        while True:
            sizes = [
                p.stat().st_size
                for p in cwd.rglob("*")
                if p.is_file() and not p.is_symlink()
            ]
            if any(s > MAX_FILE_BYTES for s in sizes) or sum(sizes) > MAX_WORK_BYTES:
                raise SolveError("Coupling exceeded its output limit.")
            codes = [p.poll() for p in processes]
            if any(code is not None and code != 0 for code in codes):
                raise SolveError(
                    "A native coupling participant failed (exit codes "
                    + str(codes)
                    + "); both logs are retained."
                )
            if all(code == 0 for code in codes):
                sizes = [
                    p.stat().st_size
                    for p in cwd.rglob("*")
                    if p.is_file() and not p.is_symlink()
                ]
                if (
                    any(s > MAX_FILE_BYTES for s in sizes)
                    or sum(sizes) > MAX_WORK_BYTES
                ):
                    raise SolveError("Coupling exceeded its output limit.")
                return
            if time.monotonic() - start > timeout_s:
                raise SolveError(
                    "Native coupling timed out; both participants were stopped."
                )
            time.sleep(0.05)
    finally:
        for process in processes:
            if process.poll() is None:
                process.kill()
            process.wait()
        for stream in streams:
            stream.close()


def probe_coupling_runtime(output="runs", *, python=None):
    executable = runtime_python(python)
    folder = new_run(CouplingReference(), output, "precice-runtime")
    worker = Path(__file__).with_name("coupling_participant.py").resolve()
    report = {"schema_version": "1.0", "kind": "precice_runtime_probe", "passed": False}
    try:
        _paired([("probe", [str(executable), str(worker), "probe"])], folder, 15)
        info = _json(_bytes(folder / "runtime.json"), "runtime.json")
        if (
            info.get("core_version") != CORE_VERSION
            or info.get("bindings_version") != BINDINGS_VERSION
        ):
            raise CaseError(
                "Coupling requires preCICE core 3.4.0 and Python bindings 3.4.0."
            )
        report.update(
            passed=bool(info.get("socket_transport_ready")),
            core_loaded=True,
            status=(
                "ready"
                if info.get("socket_transport_ready")
                else "transport_unavailable"
            ),
        )
        info["probe_directory"] = str(folder)
        info["python_executable"] = str(executable)
        info["python_sha256"] = _hash(executable)
        return info
    except Exception as exc:
        report["error"] = str(exc)
        raise NativeCheckError(
            "preCICE runtime probe failed: " + str(exc), folder
        ) from exc
    finally:
        seal_run(folder, report)


def validate_coupling_result(request, loading, compliance):
    c = CouplingReference.model_validate(request)
    expected_u, expected_f = expected_reference(c)
    x = reference_vertices()
    normalized = []
    for name, data in [("Loading", loading), ("Compliance", compliance)]:
        if (
            data.get("participant") != name
            or data.get("core_version") != CORE_VERSION
            or data.get("bindings_version") != BINDINGS_VERSION
            or data.get("finalized") is not True
        ):
            raise CaseError("Missing participant lifecycle/version evidence.")
        points = np.asarray(data.get("vertices_m"), float)
        if points.shape != (3, 3):
            raise CaseError("Invalid coupling reference interface.")
        order = []
        for point in x:
            hits = np.flatnonzero(np.all(points == point, axis=1))
            if len(hits) != 1:
                raise CaseError("Coupling interface coordinates do not bind.")
            order.append(int(hits[0]))
        history = data.get("history", [])
        if (
            len(history) != c.windows
            or data.get("checkpoints", 0) < c.windows
            or data.get("rollbacks", 0) < 1
        ):
            raise CaseError("Missing completed windows or implicit rollback evidence.")
        for i, row in enumerate(history, 1):
            if not math.isclose(
                row["time_s"], i * c.time_window_s, rel_tol=1e-10, abs_tol=1e-12
            ):
                raise CaseError("Accepted window time does not reproduce.")
        u = np.array([v["displacement_m"] for v in history], float)[:, order]
        f = np.array([v["force_n"] for v in history], float)[:, order]
        if (
            u.shape != (c.windows, 3, 3)
            or f.shape != u.shape
            or not np.isfinite(u).all()
            or not np.isfinite(f).all()
        ):
            raise CaseError("Invalid native coupled field.")
        normalized.append((u, f))
    (lu, lf), (su, sf) = normalized
    fscale = float(np.linalg.norm(expected_f, axis=1).sum())
    uscale = float(np.abs(expected_u).max())
    checks = {
        "displacement_reference_relative": float(np.abs(su - expected_u).max())
        / uscale,
        "force_reference_relative": float(np.abs(sf - expected_f).max()) / fscale,
        "consistent_displacement_relative": float(np.abs(lu - su).max()) / uscale,
        "conservative_force_relative": float(np.abs(lf - sf).max()) / fscale,
        "conservative_moment_relative": float(
            np.linalg.norm(np.cross(x, lf - sf).sum(axis=1), axis=1).max()
        )
        / fscale,
        "structural_compliance_relative": float(
            np.abs(sf - c.structural_stiffness_n_m * su).max()
        )
        / fscale,
        "loading_constitutive_relative": float(
            np.abs(
                lf
                - c.loading_stiffness_n_m
                * (
                    expected_u
                    * (c.structural_stiffness_n_m + c.loading_stiffness_n_m)
                    / c.loading_stiffness_n_m
                    - lu
                )
            ).max()
        )
        / fscale,
    }
    return {
        "schema_version": "1.0",
        "kind": "precice_protocol_result",
        "request_sha256": case_digest(c),
        "checks": checks,
        "passed": all(v <= BENCHMARK_TOLERANCE for v in checks.values()),
        "accepted_windows": c.windows,
        "displacement_m": su[-1].tolist(),
        "force_on_compliance_n": sf[-1].tolist(),
        "reaction_on_loading_n": (-lf[-1]).tolist(),
        "scope": "algebraic_two_participant_protocol_reference_only",
        "warnings": [
            "Reference participants are not FE/CFD solvers and do not certify coupled ANVIL/Whisper FSI.",
            "Reference scope: static matching three-point interfaces, single-process participants and serial implicit exchange.",
        ],
    }


def run_coupling_reference(request=None, output="runs", *, python=None, timeout_s=60):
    c = CouplingReference.model_validate(request or {})
    if not math.isfinite(timeout_s) or not 1 <= timeout_s <= 300:
        raise CaseError("Coupling timeout must be 1..300 seconds.")
    executable = runtime_python(python)
    folder = new_run(c, output, "precice-reference")
    work = folder / "native"
    work.mkdir()
    report = {
        "schema_version": "1.0",
        "kind": "precice_reference_run",
        "request_sha256": case_digest(c),
        "core_version": CORE_VERSION,
        "bindings_version": BINDINGS_VERSION,
        "passed": False,
        "status": "failed",
        "tolerance_relative": BENCHMARK_TOLERANCE,
        "native_participants_executed": False,
        "worker_sha256": _hash(Path(__file__).with_name("coupling_participant.py")),
    }
    try:
        runtime = probe_coupling_runtime(folder / "runtime", python=executable)
        report["runtime"] = runtime
        if not runtime.get("socket_transport_ready"):
            raise CaseError(
                "This host blocks network-interface discovery required by preCICE sockets. Run the native benchmark on a host with loopback networking: "
                + str(runtime.get("socket_transport_error"))
            )
        # Keep socket exchange and native library I/O outside deep archive paths.
        stage = Path(tempfile.mkdtemp(prefix="anvil-cpl-"))
        try:
            (stage / "request.json").write_text(c.model_dump_json(), encoding="utf-8")
            (stage / "precice-config.xml").write_text(
                coupling_configuration(c), encoding="utf-8"
            )
            (stage / "exchange").mkdir()
            worker = stage / "participant.py"
            shutil.copyfile(Path(__file__).with_name("coupling_participant.py"), worker)
            report["started_participants"] = []

            def started(name):
                report["started_participants"].append(name)
                report["native_participants_executed"] = (
                    len(report["started_participants"]) == 2
                )

            try:
                _paired(
                    [
                        (name, [str(executable), str(worker), name])
                        for name in ["Loading", "Compliance"]
                    ],
                    stage,
                    timeout_s,
                    on_start=started,
                )
            finally:
                copied = 0
                try:
                    for p in stage.rglob("*"):
                        if p.is_dir() and not p.is_symlink():
                            continue
                        if (
                            p.is_symlink()
                            or not p.is_file()
                            or p.stat().st_size > MAX_FILE_BYTES
                        ):
                            raise SolveError(
                                "Unsupported or oversized coupling artifact."
                            )
                        copied += p.stat().st_size
                        if copied > MAX_WORK_BYTES:
                            raise SolveError("Coupling archive exceeds its size limit.")
                        target = work / p.relative_to(stage)
                        target.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copyfile(p, target)
                except Exception:
                    report["retained_native_work_directory"] = str(stage)
                    raise
        finally:
            if not report.get("retained_native_work_directory"):
                shutil.rmtree(stage)
        loading = _json(_bytes(work / "Loading.json"), "Loading.json")
        solid = _json(_bytes(work / "Compliance.json"), "Compliance.json")
        result = validate_coupling_result(c, loading, solid)
        (folder / "result.json").write_text(
            json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8"
        )
        report.update(
            checks=result["checks"],
            passed=result["passed"],
            status=(
                "protocol_checks_passed"
                if result["passed"]
                else "protocol_checks_failed"
            ),
        )
        if not result["passed"]:
            raise SolveError("Native coupling protocol checks failed.")
        return folder, report
    except Exception as exc:
        report["error"] = str(exc)
        raise NativeCheckError(str(exc), folder) from exc
    finally:
        seal_run(folder, report)


def read_coupling_run(directory):
    root = Path(directory)
    report = _json(_bytes(root / "run.json", 128 * 1024), "run.json")
    if (
        report.get("core_version") != CORE_VERSION
        or report.get("bindings_version") != BINDINGS_VERSION
        or report.get("native_participants_executed") is not True
        or root.is_symlink()
        or report.get("kind") != "precice_reference_run"
        or report.get("passed") is not True
        or report.get("status") != "protocol_checks_passed"
        or report.get("tolerance_relative") != BENCHMARK_TOLERANCE
        or report.get("oversize_artifacts") != []
    ):
        raise CaseError("Select a complete passing coupling reference run.")
    files = report.get("files", {})
    required = {
        "request.json",
        "result.json",
        "native/precice-config.xml",
        "native/Loading.json",
        "native/Compliance.json",
        "native/participant.py",
        "native/request.json",
    }
    if not isinstance(files, dict) or not required <= files.keys() or len(files) > 128:
        raise CaseError("Incomplete coupling archive inventory.")
    total = 0
    for name, digest in files.items():
        parts = PurePosixPath(name).parts
        if (
            name != "/".join(parts)
            or not 1 <= len(parts) <= 5
            or any(not re.fullmatch("[A-Za-z0-9][A-Za-z0-9_.-]*", s) for s in parts)
            or not re.fullmatch("[0-9a-f]{64}", str(digest))
        ):
            raise CaseError("Unsafe coupling archive path/hash.")
        p = root
        for part in parts:
            p = p / part
            if p.is_symlink():
                raise CaseError("Linked coupling payload.")
        b = _bytes(p)
        total += len(b)
        if total > MAX_WORK_BYTES or _hash(p) != digest:
            raise CaseError("Coupling checksum/size mismatch.")
    if _hash(root / "native/participant.py") != report.get("worker_sha256"):
        raise CaseError("Coupling participant source does not bind to the archive.")
    c = CouplingReference.model_validate_json(_bytes(root / "request.json"))
    if _bytes(root / "native/precice-config.xml").decode("utf-8").replace(
        "\r\n", "\n"
    ) != coupling_configuration(c) or report.get("request_sha256") != case_digest(c):
        raise CaseError("Coupling request/configuration mismatch.")
    native_request = CouplingReference.model_validate_json(_bytes(root / "native/request.json"))
    if case_digest(native_request) != case_digest(c):
        raise CaseError("Native coupling request does not bind to the archived request.")
    computed = validate_coupling_result(
        c,
        _json(_bytes(root / "native/Loading.json"), "Loading.json"),
        _json(_bytes(root / "native/Compliance.json"), "Compliance.json"),
    )
    result = _json(_bytes(root / "result.json"), "result.json")
    if (
        not _same(computed, result, absolute=1e-12)
        or not _same(computed["checks"], report.get("checks"), absolute=1e-12)
        or not computed["passed"]
    ):
        raise CaseError("Coupling results do not reproduce.")
    return {"directory": root, "request": c, "report": report, "result": computed}
