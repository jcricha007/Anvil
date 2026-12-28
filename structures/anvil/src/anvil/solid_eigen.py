"""Constrained native CalculiX modal and linear buckling services (SI)."""

import json
import re
from typing import Literal
import numpy as np
from pydantic import Field, FiniteFloat, StrictInt, model_validator
from .models import Record, CaseError, SolveError
from .solids import SolidCase, applied_forces
from .calculix import render_solid_deck, calculix_executable, solve_solid
from .engineering_runs import new_run, seal_run
from .io import case_digest
from .mystran_native import (
    _execute,
    _hash,
    _text,
    NativeCheckError,
    MAX_FILE_BYTES,
    MAX_WORK_BYTES,
)
from .native_workspace import native_workspace

EIGEN_TOLERANCE = 2e-4
BACKWARD_TOLERANCE = 2e-6


class SolidEigenRequest(Record):
    schema_version: Literal["1.0"] = "1.0"
    kind: Literal["solid_eigen"] = "solid_eigen"
    analysis: Literal["modal", "buckling"] = "modal"
    case: SolidCase
    modes: StrictInt = Field(default=6, ge=1, le=20)
    density_kg_m3: FiniteFloat | None = Field(default=None, gt=0)
    timeout_s: FiniteFloat = Field(default=300, gt=0, le=3600)

    @model_validator(mode="after")
    def supported(self):
        fixed = {(s.node, d) for s in self.case.supports for d in s.dofs}
        if 3 * len(self.case.mesh.nodes) - len(fixed) < self.modes + 2:
            raise ValueError("Request at least two fewer modes than free DOFs.")
        if self.analysis == "modal":
            if self.density_kg_m3 is None:
                raise ValueError(
                    "Modal analysis requires explicit positive density in kg/m³."
                )
            if self.case.forces or self.case.surface_loads:
                raise ValueError(
                    "Unloaded modal analysis requires clearing loads; prestress is unsupported."
                )
        else:
            if any(s.pressure_pa for s in self.case.surface_loads):
                raise ValueError(
                    "Buckling pressure/follower loads are not yet qualified; use dead forces."
                )
            if not np.any(applied_forces(self.case)):
                raise ValueError("Buckling requires a nonzero reference force pattern.")
        return self


def validated_eigen(request):
    return SolidEigenRequest.model_validate(
        request.model_dump() if isinstance(request, SolidEigenRequest) else request
    )


def render_eigen_deck(request, *, matrices=False):
    r = validated_eigen(request)
    static = render_solid_deck(r.case)
    head = static.split("*STEP\n")[0]
    head = head.replace("ANVIL SI linear static solid", "ANVIL SI " + r.analysis)
    if r.analysis == "modal":
        head = head.replace(
            "*SOLID SECTION", f"*DENSITY\n{r.density_kg_m3:.12e}\n*SOLID SECTION"
        )
    procedure = "*FREQUENCY" if r.analysis == "modal" else "*BUCKLE"
    if matrices:
        procedure += ", SOLVER=MATRIXSTORAGE"
    lines = [
        head.rstrip(),
        "*STEP",
        procedure,
        f"{r.modes}, 1.e-8" if r.analysis == "buckling" else str(r.modes),
    ]
    if r.analysis == "buckling":
        loads = applied_forces(r.case, include_pressure=False)
        lines += ["*CLOAD"] + [
            f"{i+1}, {d+1}, {v:.12e}"
            for i, row in enumerate(loads)
            for d, v in enumerate(row)
            if v
        ]
    lines += ["*NODE FILE", "U", "*NODE PRINT, NSET=ALLN", "U", "*END STEP"]
    return "\n".join(lines) + "\n"


def export_eigen_input(request, root="runs"):
    r = validated_eigen(request)
    decks = [render_eigen_deck(r, matrices=flag) for flag in [False, True]]
    folder = new_run(r, root, "eigen-input")
    for name, deck in zip(["model.inp", "matrices.inp"], decks):
        (folder / name).write_bytes(deck.encode("ascii"))
    seal_run(
        folder,
        dict(
            kind="solid_eigen_input",
            status="export_only",
            passed=False,
            native_solver_executed=False,
        ),
    )
    return folder


def solve_eigen(request, root="runs", *, executable=None, cancel_event=None):
    from .eigen_results import eigen_result
    from . import __version__

    r = validated_eigen(request)
    decks = [render_eigen_deck(r, matrices=flag) for flag in [False, True]]
    binary = calculix_executable(executable)
    folder = new_run(r, root, "eigen")
    report = dict(
        schema_version="1.0",
        kind="solid_eigen_run",
        backend="calculix",
        backend_version="2.23",
        application_version=__version__,
        analysis=r.analysis,
        request_sha256=case_digest(r),
        executable_sha256=_hash(binary),
        tolerance_relative=EIGEN_TOLERANCE,
        backward_tolerance=BACKWARD_TOLERANCE,
        native_solver_executed=False,
        native_solver_completed=False,
        passed=False,
        status="failed",
    )
    try:
        if r.analysis == "buckling":
            preload = solve_solid(
                r.case,
                folder / "preload",
                executable=binary,
                timeout_s=r.timeout_s,
                cancel_event=cancel_event,
            )
            report["preload_directory"] = preload.relative_to(folder).as_posix()
        for stage, deck in zip(["native", "matrices"], decks):
            archive = folder / stage
            archive.mkdir()
            stage_report = {}
            report[stage + "_execution"] = stage_report
            with native_workspace(archive, stage_report) as work:
                (work / "model.inp").write_bytes(deck.encode("ascii"))
                _execute(
                    [str(binary), "-v"],
                    work,
                    min(10, r.timeout_s),
                    "version",
                    solver_name="CalculiX",
                    allowed_exit_codes=(0, 201),
                    cancel_event=cancel_event,
                )
                if not re.search(
                    r"\bVersion\s+2\.23\b", _text(work / "version.stdout.log")
                ):
                    raise SolveError("Eigenanalysis requires CalculiX 2.23.")
                _execute(
                    [str(binary), "-i", "model"],
                    work,
                    r.timeout_s,
                    "solve",
                    solver_name="CalculiX",
                    cancel_event=cancel_event,
                    on_start=lambda: report.update(native_solver_executed=True),
                )
                log = _text(work / "solve.stdout.log")
                if "Job finished" not in log or "*ERROR" in log.upper():
                    raise SolveError("Incomplete native eigenanalysis stage.")
            if _hash(binary) != report["executable_sha256"]:
                raise SolveError("Native executable changed during eigenanalysis.")
        report["native_solver_completed"] = True
        result = eigen_result(r, folder)
        (folder / "result.json").write_text(
            json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8"
        )
        # Bound the complete portable archive as well as each native stage.
        # A job must not be advertised as checked if its own reader would reject
        # the combined matrices/reference/results for exceeding the budgets.
        sizes = [p.stat().st_size for p in folder.rglob("*") if p.is_file()]
        if any(size > MAX_FILE_BYTES for size in sizes) or sum(sizes) > MAX_WORK_BYTES:
            raise SolveError(
                "Eigenanalysis archive exceeds the configured size budget."
            )
        if r.analysis == "modal":
            from .modal_participation import modal_participation

            modal_participation(r, result, folder)
        report.update(
            checks=result["checks"],
            passed=result["passed"],
            status="eigen_checks_passed" if result["passed"] else "eigen_checks_failed",
        )
        if not result["passed"]:
            raise SolveError(
                "Native eigenpairs failed matrix/shape consistency checks."
            )
        return folder
    except Exception as exc:
        report["error"] = str(exc)
        raise NativeCheckError(str(exc), folder) from exc
    finally:
        seal_run(folder, report)
        if report.get("preload_directory"):
            name = report["preload_directory"] + "/run.json"
            report["files"][name] = _hash(folder / name)
            (folder / "run.json").write_text(
                json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8"
            )
