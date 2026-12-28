"""Bounded native nonlinear static analysis; no Python equation solver."""

import json
import re
from typing import Literal
import numpy as np
from pydantic import Field, FiniteFloat, StrictInt, model_validator
from .models import Record, SolveError
from .solids import SolidCase, applied_forces
from .calculix import render_solid_deck, calculix_executable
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

NONLINEAR_TOLERANCE = 5e-3


def matches_dead_force_deck(case, expected, actual):
    """Bind exact deck structure and dead forces, allowing only integration roundoff.

    BLAS kernels can change the last printed CLOAD digits or tiny corner-force
    residuals from quadratic face quadrature. No other deck section is relaxed.
    """
    if expected == actual:
        return True
    try:
        def split(data):
            lines = data.decode("ascii").splitlines(keepends=True)
            starts = [i for i, line in enumerate(lines) if line == "*CLOAD\n"]
            if len(starts) != 1:
                raise ValueError("Expected one dead-force block.")
            start = starts[0] + 1
            end = next(i for i in range(start, len(lines)) if lines[i].startswith("*"))
            values = np.zeros((len(case.mesh.nodes), 3))
            seen = set()
            for line in lines[start:end]:
                parts = line.strip().split(",")
                if len(parts) != 3:
                    raise ValueError("Invalid dead-force row.")
                node, dof, value = int(parts[0]), int(parts[1]), float(parts[2])
                key = (node, dof)
                if (not 1 <= node <= len(values) or not 1 <= dof <= 3
                        or key in seen or not np.isfinite(value)):
                    raise ValueError("Invalid or duplicate dead-force DOF.")
                seen.add(key)
                values[node - 1, dof - 1] = value
            return lines[:start] + lines[end:], values

        scaffold, reference = split(expected)
        other, loads = split(actual)
        scale = max(float(np.abs(reference).sum()), 1e-300)
        return (np.isfinite(scale) and scaffold == other
                and bool(np.max(np.abs(reference - loads)) <= 2e-12 * scale))
    except (ValueError, UnicodeError, StopIteration, OverflowError):
        return False


class PlasticPoint(Record):
    true_yield_stress_pa: FiniteFloat = Field(gt=0)
    equivalent_plastic_strain: FiniteFloat = Field(ge=0, le=1)


def validate_plastic_curve(curve):
    if curve:
        if len(curve) < 2 or curve[0].equivalent_plastic_strain != 0:
            raise ValueError("Plastic curve needs at least two points, starting at zero plastic strain.")
        for a, b in zip(curve, curve[1:]):
            if (b.equivalent_plastic_strain <= a.equivalent_plastic_strain
                    or b.true_yield_stress_pa < a.true_yield_stress_pa):
                raise ValueError("Plastic strain must increase and yield stress must not decrease.")


class SolidNonlinearRequest(Record):
    schema_version: Literal["1.0"] = "1.0"
    kind: Literal["solid_nonlinear"] = "solid_nonlinear"
    case: SolidCase
    # Finite-deformation kinematics also accompany CalculiX isotropic plasticity.
    kinematics: Literal["large_deformation"] = "large_deformation"
    plastic_curve: list[PlasticPoint] = Field(default_factory=list, max_length=100)
    initial_increment: FiniteFloat = Field(default=0.1, gt=0, le=1)
    minimum_increment: FiniteFloat = Field(default=1e-6, gt=0, le=1)
    maximum_increment: FiniteFloat = Field(default=0.1, gt=0, le=1)
    maximum_increments: StrictInt = Field(default=100, ge=1, le=200)
    timeout_s: FiniteFloat = Field(default=300, gt=0, le=3600)

    @classmethod
    def validated(cls, request):
        return cls.model_validate(
            request.model_dump() if isinstance(request, cls) else request
        )

    @model_validator(mode="after")
    def supported(self):
        r = self
        if not r.minimum_increment <= r.initial_increment <= r.maximum_increment:
            raise ValueError("Require minimum <= initial <= maximum increment.")
        if any(s.pressure_pa for s in r.case.surface_loads):
            raise ValueError(
                "Nonlinear pressure/follower loads are not qualified; use dead forces."
            )
        if not np.any(applied_forces(r.case)):
            raise ValueError("Nonlinear static analysis requires nonzero dead forces.")
        validate_plastic_curve(r.plastic_curve)
        return r


def render_nonlinear_deck(request):
    r = SolidNonlinearRequest.validated(request)
    head = render_solid_deck(r.case).split("*STEP\n")[0]
    head = head.replace(
        "ANVIL SI linear static solid", "ANVIL SI nonlinear static solid"
    )
    if r.plastic_curve:
        curve = "*PLASTIC, HARDENING=ISOTROPIC\n" + "".join(
            f"{p.true_yield_stress_pa:.12e}, {p.equivalent_plastic_strain:.12e}\n"
            for p in r.plastic_curve
        )
        head = head.replace("*SOLID SECTION", curve + "*SOLID SECTION")
    lines = [
        head.rstrip(),
        f"*STEP, NLGEOM, INC={r.maximum_increments}",
        "*STATIC",
        f"{r.initial_increment:.12e}, 1., {r.minimum_increment:.12e}, {r.maximum_increment:.12e}",
        "*CLOAD",
    ]
    lines += [
        f"{i+1}, {d+1}, {v:.12e}"
        for i, row in enumerate(applied_forces(r.case))
        for d, v in enumerate(row)
        if v
    ]
    lines += [
        "*NODE FILE, FREQUENCY=1",
        "U",
        "*NODE PRINT, NSET=ALLN, FREQUENCY=1",
        "U, RF",
        "*EL PRINT, ELSET=ALLE, FREQUENCY=1",
        "S, PEEQ" if r.plastic_curve else "S",
        "*END STEP",
    ]
    return "\n".join(lines) + "\n"


def export_nonlinear_input(request, root="runs"):
    r = SolidNonlinearRequest.validated(request)
    deck = render_nonlinear_deck(r)
    folder = new_run(r, root, "nonlinear-input")
    (folder / "model.inp").write_bytes(deck.encode("ascii"))
    seal_run(
        folder,
        dict(
            kind="solid_nonlinear_input",
            status="export_only",
            passed=False,
            native_solver_executed=False,
            request_sha256=case_digest(r),
        ),
    )
    return folder


def solve_nonlinear(request, root="runs", *, executable=None, cancel_event=None):
    from .nonlinear_results import nonlinear_result, convergence_history
    from . import __version__

    r = SolidNonlinearRequest.validated(request)
    deck = render_nonlinear_deck(r)
    binary = calculix_executable(executable)
    folder = new_run(r, root, "nonlinear")
    archive = folder / "native"
    archive.mkdir()
    report = dict(
        schema_version="1.0",
        kind="solid_nonlinear_run",
        backend="calculix",
        backend_version="2.23",
        application_version=__version__,
        request_sha256=case_digest(r),
        executable_sha256=_hash(binary),
        tolerance_relative=NONLINEAR_TOLERANCE,
        native_solver_executed=False,
        native_solver_completed=False,
        passed=False,
        status="failed",
    )
    try:
        with native_workspace(archive, report) as work:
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
                raise SolveError("Nonlinear analysis requires CalculiX 2.23.")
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
                raise SolveError("CalculiX did not complete the nonlinear load path.")
        if _hash(binary) != report["executable_sha256"]:
            raise SolveError("Native executable changed during nonlinear analysis.")
        report["native_solver_completed"] = True
        result = nonlinear_result(r, archive)
        (folder / "result.json").write_text(
            json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8"
        )
        sizes = [p.stat().st_size for p in folder.rglob("*") if p.is_file()]
        if any(s > MAX_FILE_BYTES for s in sizes) or sum(sizes) > MAX_WORK_BYTES:
            raise SolveError("Nonlinear archive exceeds the configured size budget.")
        report.update(
            checks=result["checks"],
            passed=result["passed"],
            status=(
                "equilibrium_checks_passed"
                if result["passed"]
                else "equilibrium_checks_failed"
            ),
        )
        if not result["passed"]:
            raise SolveError(
                "Nonlinear increments failed independent equilibrium checks."
            )
        return folder
    except Exception as exc:
        message = str(exc)
        log_path = archive / "solve.stdout.log"
        if log_path.is_file() and log_path.stat().st_size <= MAX_FILE_BYTES:
            try:
                errors = [
                    line.strip()
                    for line in _text(log_path).splitlines()
                    if "*ERROR" in line.upper()
                ][:20]
                if errors:
                    report["native_error_messages"] = errors
                    message += " " + " ".join(errors)
            except (OSError, SolveError):
                pass  # Preserve the original native exception and its diagnostics.
        report["error"] = message
        raise NativeCheckError(message, folder) from exc
    finally:
        # Preserve accepted increments and raw native iteration/cutback logs even on failure.
        if (archive / "model.sta").is_file():
            try:
                report["convergence_history"] = convergence_history(
                    _text(archive / "model.sta")
                )
            except Exception as exc:
                report["convergence_diagnostic_error"] = str(exc)
        seal_run(folder, report)
