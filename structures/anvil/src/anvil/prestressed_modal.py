"""Elastic prestressed modes bound to an independently replayed static state."""

import json
import re
from pathlib import Path
from typing import Literal
import numpy as np
from pydantic import Field, FiniteFloat, StrictInt, model_validator
from .models import Record, CaseError, SolveError
from .solid_nonlinear import (
    SolidNonlinearRequest,
    render_nonlinear_deck,
    solve_nonlinear,
)
from .solids import EDGES
from .calculix import calculix_executable
from .io import case_digest
from .engineering_runs import new_run
from .mystran_native import _execute, _hash, _text, NativeCheckError
from .native_workspace import native_workspace

MAX_PRESTRESSED_DOFS = 3000
PRELOAD_MATCH_TOLERANCE = 2e-5
ELASTIC_CHECK_TOLERANCE = 2e-4
MAX_PRELOAD_STRAIN = 0.01
MIN_TANGENT_PIVOT = 1e-10


class PrestressedModalRequest(Record):
    schema_version: Literal["1.0"] = "1.0"
    kind: Literal["prestressed_modal"] = "prestressed_modal"
    preload: SolidNonlinearRequest
    density_kg_m3: FiniteFloat = Field(gt=0)
    modes: StrictInt = Field(default=6, ge=1, le=20)
    timeout_s: FiniteFloat = Field(default=300, gt=0, le=3600)
    source_manifest_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @property
    def case(self):
        return self.preload.case

    @property
    def analysis(self):
        return "modal"

    @classmethod
    def validated(cls, value):
        return cls.model_validate(
            value.model_dump() if isinstance(value, cls) else value
        )

    @model_validator(mode="after")
    def supported(self):
        if self.preload.plastic_curve:
            raise ValueError(
                "Prestressed modes require elastic preload; plastic tangent semantics are not qualified."
            )
        fixed = {(s.node, d) for s in self.case.supports for d in s.dofs}
        free = 3 * len(self.case.mesh.nodes) - len(fixed)
        if not self.modes + 2 <= free <= MAX_PRESTRESSED_DOFS:
            raise ValueError(
                f"Prestressed modes require modes + 2 through {MAX_PRESTRESSED_DOFS} free DOFs for the bounded tangent audit."
            )
        x = np.asarray(self.case.mesh.nodes)
        size = float(np.ptp(x, axis=0).max())
        for row in self.case.mesh.tetrahedra:
            corners = x[list(row[:4])]
            expected = np.array([(corners[a] + corners[b]) / 2 for a, b in EDGES])
            if np.max(np.abs(x[list(row[4:])] - expected)) > size * 1e-10:
                raise ValueError(
                    "Prestressed modes currently require straight-sided C3D10 elements."
                )
        return self


def request_from_preload(directory, *, density_kg_m3, modes=6, timeout_s=300):
    from .nonlinear_archives import read_nonlinear_run

    loaded = read_nonlinear_run(directory)
    return PrestressedModalRequest(
        preload=loaded["request"],
        density_kg_m3=density_kg_m3,
        modes=modes,
        timeout_s=timeout_s,
        source_manifest_sha256=_hash(Path(directory) / "run.json"),
    )


def render_prestressed_deck(request, *, matrices=False):
    r = PrestressedModalRequest.validated(request)
    base = render_nonlinear_deck(r.preload).replace(
        "*SOLID SECTION", f"*DENSITY\n{r.density_kg_m3:.12e}\n*SOLID SECTION"
    )
    procedure = "*FREQUENCY, SOLVER=MATRIXSTORAGE" if matrices else "*FREQUENCY"
    # MATRIXSTORAGE has no eigen-count data line; it exits after exporting matrices.
    lines = [base.rstrip(), "*STEP, PERTURBATION", procedure]
    if not matrices:
        lines.append(str(r.modes))
    lines += [
        "*NODE FILE",
        "U",
        "*NODE PRINT, NSET=ALLN",
        "U",
        "*EL PRINT, ELSET=ALLE, FREQUENCY=0",
        "S",
        "*END STEP",
    ]
    return "\n".join(lines) + "\n"


def _cancel(event):
    if event is not None and event.is_set():
        raise CaseError("Prestressed modal job cancelled; native diagnostics retained.")


def export_prestressed_input(request, root="runs"):
    from .engineering_runs import seal_run

    r = PrestressedModalRequest.validated(request)
    decks = {
        "preload.inp": render_nonlinear_deck(r.preload),
        "model.inp": render_prestressed_deck(r),
        "matrices.inp": render_prestressed_deck(r, matrices=True),
    }
    folder = new_run(r, root, "prestressed-input")
    for name, deck in decks.items():
        (folder / name).write_bytes(deck.encode("ascii"))
    seal_run(
        folder,
        dict(
            kind="prestressed_modal_input",
            status="export_only",
            passed=False,
            native_solver_executed=False,
        ),
    )
    return folder


def solve_prestressed_modal(
    request, root="runs", *, executable=None, preload_directory=None, cancel_event=None
):
    from . import __version__
    from .nonlinear_archives import read_nonlinear_run, copy_nonlinear_run
    from .nonlinear_study_archives import seal_study, check_study_budget
    from .prestressed_results import prestressed_result, check_preload_elasticity
    from .modal_participation import modal_participation

    r = PrestressedModalRequest.validated(request)
    _cancel(cancel_event)
    if (preload_directory is None) != (r.source_manifest_sha256 is None):
        raise CaseError(
            "An existing preload requires its exact source manifest hash and directory together."
        )
    if preload_directory is not None:
        source = read_nonlinear_run(preload_directory)
        if (
            case_digest(source["request"]) != case_digest(r.preload)
            or _hash(Path(preload_directory) / "run.json") != r.source_manifest_sha256
        ):
            raise CaseError(
                "Preload changed since selection or differs from the requested equilibrium."
            )
        check_preload_elasticity(r, source["result"]["frames"][-1])
        # Never create a new run inside its immutable source.
        output = Path(root).resolve()
        if (
            output == Path(preload_directory).resolve()
            or Path(preload_directory).resolve() in output.parents
        ):
            raise CaseError(
                "Create the prestressed run outside its immutable preload source."
            )
    binary = calculix_executable(executable)
    folder = new_run(r, root, "prestressed-modal")
    report = dict(
        schema_version="1.0",
        kind="prestressed_modal_run",
        backend="calculix",
        backend_version="2.23",
        application_version=__version__,
        request_sha256=case_digest(r),
        executable_sha256=_hash(binary),
        native_solver_executed=False,
        native_solver_completed=False,
        passed=False,
        status="failed",
    )
    try:
        _cancel(cancel_event)
        if preload_directory is None:
            pre = solve_nonlinear(
                r.preload,
                folder / "preload",
                executable=binary,
                cancel_event=cancel_event,
            )
        else:
            pre = copy_nonlinear_run(preload_directory, folder / "preload")
            if _hash(pre / "run.json") != r.source_manifest_sha256:
                raise CaseError("Preload changed during copy.")
        source = read_nonlinear_run(pre)
        if (
            case_digest(source["request"]) != case_digest(r.preload)
            or source["report"]["executable_sha256"] != report["executable_sha256"]
        ):
            raise CaseError("Preload request or CalculiX executable identity differs.")
        check_preload_elasticity(r, source["result"]["frames"][-1])
        report.update(
            preload_directory=pre.relative_to(folder).as_posix(),
            preload_manifest_sha256=_hash(pre / "run.json"),
        )
        for stage in ("native", "matrices"):
            _cancel(cancel_event)
            archive = folder / stage
            archive.mkdir()
            execution = {}
            report[stage + "_execution"] = execution
            with native_workspace(archive, execution) as work:
                (work / "model.inp").write_bytes(
                    render_prestressed_deck(r, matrices=stage == "matrices").encode(
                        "ascii"
                    )
                )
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
                    raise SolveError(
                        "Prestressed modal analysis requires CalculiX 2.23."
                    )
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
                if (
                    "Job finished" not in log
                    or "*ERROR" in log.upper()
                    or "Perturbation parameter is active" not in log
                ):
                    raise SolveError("Incomplete native prestressed modal stage.")
            if _hash(binary) != report["executable_sha256"]:
                raise SolveError("CalculiX executable changed during the run.")
            check_study_budget(folder)
        _cancel(cancel_event)
        report["native_solver_completed"] = True
        result = prestressed_result(r, folder, source)
        modal_participation(r, result, folder)
        _cancel(cancel_event)
        (folder / "result.json").write_text(
            json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8"
        )
        check_study_budget(folder)
        report.update(
            checks=result["checks"], passed=True, status="prestressed_checks_passed"
        )
        return folder
    except Exception as exc:
        report.update(
            error=str(exc),
            status="cancelled"
            if cancel_event is not None and cancel_event.is_set()
            else "failed",
        )
        raise NativeCheckError(str(exc), folder) from exc
    finally:
        seal_study(folder, report)
