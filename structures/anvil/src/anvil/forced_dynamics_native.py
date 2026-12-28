"""Fresh CalculiX basis, independent matrix export and native modal dynamics."""

import json
import re
from .forced_dynamics import ForcedDynamicsRequest
from .solid_eigen import render_eigen_deck
from .solids import applied_forces
from .calculix import calculix_executable
from .native_workspace import native_workspace
from .engineering_runs import new_run, seal_run
from .io import case_digest
from .models import SolveError
from .beam_archives import _bytes
from .mystran_native import (
    _execute,
    _hash,
    _text,
    NativeCheckError,
    MAX_FILE_BYTES,
    MAX_WORK_BYTES,
)


def forced_decks(request):
    r = ForcedDynamicsRequest.model_validate(
        request.model_dump() if isinstance(request, ForcedDynamicsRequest) else request
    )
    eigen = r.eigen_request()
    basis = render_eigen_deck(eigen).replace(
        "*FREQUENCY\n", "*FREQUENCY, STORAGE=YES\n"
    )
    matrices = render_eigen_deck(eigen, matrices=True)
    dynamic = render_eigen_deck(eigen).split("*STEP\n")[0]
    dynamic += "*AMPLITUDE, NAME=HISTORY\n"
    dynamic += "".join(f"{t:.12e}, {v:.12e}\n" for t, v in zip(r.times, r.load_factors))
    dynamic += (
        f"*STEP, INC={len(r.load_factors) + 2}\n*MODAL DYNAMIC\n"
        f"{r.dt_s:.12e}, {r.times[-1]:.12e}\n*MODAL DAMPING\n1,{r.modes},{r.damping_ratio:.12e}\n"
        "*CLOAD, AMPLITUDE=HISTORY\n"
    )
    dynamic += "".join(
        f"{i + 1},{d + 1},{v:.12e}\n"
        for i, row in enumerate(applied_forces(r.case))
        for d, v in enumerate(row)
        if v
    )
    dynamic += "*NODE FILE, FREQUENCY=1\nU,V\n*NODE PRINT, NSET=ALLN, FREQUENCY=1\nU,V\n*EL PRINT, ELSET=ALLE, FREQUENCY=1\nS\n*END STEP\n"
    return dict(native=basis, matrices=matrices, dynamic=dynamic)


def check_stage(root):
    version = _text(root / "version.stdout.log")
    log = _text(root / "solve.stdout.log") + _text(root / "solve.stderr.log")
    if (
        not re.search(r"\bVersion\s+2\.23\b", version)
        or "Job finished" not in log
        or "*ERROR" in log.upper()
        or "parameter not recognized" in log.lower()
    ):
        raise SolveError(
            "Incomplete or unsupported CalculiX 2.23 forced-dynamics stage."
        )


def solve_forced_dynamics(request, root="runs", *, executable=None, cancel_event=None):
    from .forced_dynamics_results import forced_result
    from . import __version__

    r = ForcedDynamicsRequest.model_validate(
        request.model_dump() if isinstance(request, ForcedDynamicsRequest) else request
    )
    binary = calculix_executable(executable)
    folder = new_run(r, root, "forced-dynamics")
    report = dict(
        schema_version="1.0",
        kind="forced_dynamics_run",
        backend="calculix",
        backend_version="2.23",
        application_version=__version__,
        request_sha256=case_digest(r),
        executable_sha256=_hash(binary),
        native_solver_executed=False,
        native_solver_completed=False,
        status="failed",
        passed=False,
    )
    try:
        for stage, deck in forced_decks(r).items():
            archive = folder / stage
            archive.mkdir()
            state = {}
            report[stage + "_execution"] = state
            with native_workspace(archive, state) as work:
                (work / "model.inp").write_bytes(deck.encode("ascii"))
                if stage == "dynamic":
                    (work / "model.eig").write_bytes(
                        _bytes(folder / "native/model.eig")
                    )
                _execute(
                    [str(binary), "-v"],
                    work,
                    min(r.timeout_s, 10),
                    "version",
                    solver_name="CalculiX",
                    allowed_exit_codes=(0, 201),
                    cancel_event=cancel_event,
                )
                if not re.search(
                    r"\bVersion\s+2\.23\b", _text(work / "version.stdout.log")
                ):
                    raise SolveError("Forced dynamics requires CalculiX 2.23.")
                _execute(
                    [str(binary), "-i", "model"],
                    work,
                    r.timeout_s,
                    "solve",
                    solver_name="CalculiX",
                    cancel_event=cancel_event,
                    on_start=lambda: report.update(native_solver_executed=True),
                )
                check_stage(work)
            if _hash(binary) != report["executable_sha256"]:
                raise SolveError("CalculiX executable changed during forced dynamics.")
        if cancel_event is not None and cancel_event.is_set():
            raise SolveError("Forced dynamics cancelled.")
        report["native_solver_completed"] = True
        result = forced_result(r, folder)
        (folder / "result.json").write_text(
            json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8"
        )
        report.update(
            passed=result["passed"],
            status="response_checks_passed"
            if result["passed"]
            else "response_checks_failed",
            frame_checks=[f["checks"] for f in result["frames"]],
        )
        sizes = [p.stat().st_size for p in folder.rglob("*") if p.is_file()]
        if any(s > MAX_FILE_BYTES for s in sizes) or sum(sizes) > MAX_WORK_BYTES:
            raise SolveError("Forced dynamics archive exceeds its size budget.")
        if not result["passed"]:
            raise SolveError(
                "Native forced response failed independent field/energy checks."
            )
        return folder
    except Exception as exc:
        report.update(
            error=str(exc),
            passed=False,
            status="cancelled"
            if cancel_event is not None and cancel_event.is_set()
            else "failed",
        )
        raise NativeCheckError(str(exc), folder) from exc
    finally:
        seal_run(folder, report)


def export_forced_input(request, root="runs"):
    r = ForcedDynamicsRequest.model_validate(
        request.model_dump() if isinstance(request, ForcedDynamicsRequest) else request
    )
    folder = new_run(r, root, "forced-input")
    for stage, deck in forced_decks(r).items():
        (folder / (stage + ".inp")).write_bytes(deck.encode("ascii"))
    seal_run(
        folder,
        dict(
            kind="forced_dynamics_input",
            status="export_only",
            passed=False,
            native_solver_executed=False,
        ),
    )
    return folder
