"""Bounded native contact execution, solver-free replay and checked exports."""

import csv
import hashlib
import json
from pathlib import Path
import re
import numpy as np
from .models import CaseError, SolveError
from .contact import ContactRequest, render_contact_deck
from .contact_results import contact_result
from .calculix import calculix_executable
from .engineering_runs import new_run
from .nonlinear_study_archives import seal_study, check_study_budget, _path
from .nonlinear_archives import _outside
from .native_workspace import native_workspace
from .mystran_native import _execute, _hash, _text, NativeCheckError, MAX_WORK_BYTES
from .beam_archives import _bytes, _json, _same
from .io import case_digest


def solve_contact(request, root="runs", *, executable=None, cancel_event=None):
    r = ContactRequest.validated(request)
    if cancel_event is not None and cancel_event.is_set():
        raise CaseError("Contact solve cancelled before execution.")
    binary = calculix_executable(executable)
    folder = new_run(r, root, "contact")
    work = folder / "native"
    work.mkdir()
    report = dict(
        schema_version="1.0",
        kind="planar_contact_run",
        backend_version="2.23",
        request_sha256=case_digest(r),
        executable_sha256=_hash(binary),
        native_solver_executed=False,
        native_solver_completed=False,
        status="failed",
        passed=False,
    )
    try:
        with native_workspace(work, report) as execution:
            (execution / "model.inp").write_bytes(
                render_contact_deck(r).encode("ascii")
            )
            _execute(
                [str(binary), "-v"],
                execution,
                min(r.recipe.timeout_s, 10),
                "version",
                solver_name="CalculiX",
                allowed_exit_codes=(0, 201),
                cancel_event=cancel_event,
            )
            if not re.search(
                r"\bVersion\s+2\.23\b", _text(execution / "version.stdout.log")
            ):
                raise SolveError("Contact requires CalculiX 2.23.")
            _execute(
                [str(binary), "-i", "model"],
                execution,
                r.recipe.timeout_s,
                "solve",
                solver_name="CalculiX",
                cancel_event=cancel_event,
                on_start=lambda: report.update(native_solver_executed=True),
            )
            log = _text(execution / "solve.stdout.log")
            if (
                "*ERROR" in log.upper()
                or "Job finished" not in log
                or _hash(binary) != report["executable_sha256"]
            ):
                raise SolveError(
                    "Contact native execution did not complete unchanged and error-free."
                )
            report["native_solver_completed"] = True
        result = contact_result(r, _text(work / "model.dat"), _text(work / "model.sta"))
        (folder / "result.json").write_text(
            json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8"
        )
        check_study_budget(folder)
        if not result["passed"]:
            failed = sorted(
                {
                    k
                    for row in result["frames"]
                    for k, v in row["checks"].items()
                    if v["utilization"] > 1
                }
            )
            raise SolveError("Contact checks failed: " + ", ".join(failed))
        report.update(passed=True, status="contact_checks_passed")
        return folder
    except Exception as exc:
        report["error"] = str(exc)
        if cancel_event is not None and cancel_event.is_set():
            report["status"] = "cancelled"
        raise NativeCheckError(str(exc), folder) from exc
    finally:
        seal_study(folder, report)


def _same_result(expected, stored):
    if not isinstance(stored, dict) or expected.keys() != stored.keys():
        return False
    left = {k: v for k, v in expected.items() if k != "frames"}
    right = {k: v for k, v in stored.items() if k != "frames"}
    if (
        not _same(left, right, absolute=1e-12)
        or not isinstance(stored["frames"], list)
        or len(expected["frames"]) != len(stored["frames"])
    ):
        return False
    for a, b in zip(expected["frames"], stored["frames"]):
        if not isinstance(b, dict) or a.keys() != b.keys():
            return False
        if not _same(
            {k: v for k, v in a.items() if k != "checks"},
            {k: v for k, v in b.items() if k != "checks"},
            absolute=1e-12,
        ):
            return False
        if (
            not isinstance(b["checks"], dict)
            or a["checks"].keys() != b["checks"].keys()
        ):
            return False
        for key, v in a["checks"].items():
            other = b["checks"][key]
            # Pure rigid translation in an entirely open case cancels to
            # strains around 1e-18. BLAS kernels can change those last bits.
            # This floor applies only to replay of the kinematic error, not
            # the physical acceptance limit or any stored physical field.
            absolute = max(
                v["limit"] * 2e-6,
                1e-17 if key == "kinematic_strain" else 0.0,
            )
            if (
                not isinstance(other, dict)
                or other.keys() != v.keys()
                or not _same(v["limit"], other["limit"])
                or not _same(v["error"], other["error"], absolute=absolute)
                or not _same(
                    v["utilization"],
                    other["utilization"],
                    absolute=absolute / v["limit"],
                )
            ):
                return False
    return True


def read_contact_run(directory, *, expected_report=None):
    root = Path(directory)
    if root.is_symlink() or not root.is_dir():
        raise CaseError("Choose a regular contact archive.")
    report = _json(_bytes(root / "run.json", 512 * 1024), "contact run.json")
    required = dict(
        schema_version="1.0",
        kind="planar_contact_run",
        status="contact_checks_passed",
        backend_version="2.23",
        passed=True,
        native_solver_executed=True,
        native_solver_completed=True,
        linked_artifacts=[],
        oversize_artifacts=[],
    )
    if (
        any(
            report.get(k) != v or (isinstance(v, bool) and report.get(k) is not v)
            for k, v in required.items()
        )
        or "error" in report
    ):
        raise CaseError("Only complete checked contact archives can be reviewed.")
    if not isinstance(report.get("executable_sha256"), str) or not re.fullmatch(
        "[0-9a-f]{64}", report["executable_sha256"]
    ):
        raise CaseError("Invalid native executable identity.")
    if expected_report is not None and report != expected_report:
        raise CaseError("Contact archive changed since review; reopen it.")
    files = report.get("files")
    required_files = {
        "request.json",
        "result.json",
        "native/model.inp",
        "native/model.dat",
        "native/model.sta",
        "native/version.stdout.log",
        "native/version.stderr.log",
        "native/solve.stdout.log",
        "native/solve.stderr.log",
    }
    if (
        not isinstance(files, dict)
        or not required_files <= files.keys()
        or len(files) > 32
    ):
        raise CaseError("Invalid contact archive inventory.")
    total = 0
    for name, digest in files.items():
        if name not in {"request.json", "result.json"} and not re.fullmatch(
            r"native/[A-Za-z0-9][A-Za-z0-9_.-]*", name
        ):
            raise CaseError("Unrecognized contact artifact.")
        data = _bytes(_path(root, name))
        total += len(data)
        if total > MAX_WORK_BYTES or hashlib.sha256(data).hexdigest() != digest:
            raise CaseError("Contact archive checksum or size mismatch.")
    actual = set()
    for path in root.rglob("*"):
        if path.is_symlink():
            raise CaseError("Linked contact artifact.")
        if path.is_file() and path != root / "run.json":
            actual.add(path.relative_to(root).as_posix())
    if actual != files.keys():
        raise CaseError("Unlisted or missing contact artifact.")
    r = ContactRequest.model_validate(
        _json(_bytes(root / "request.json"), "contact request")
    )
    if case_digest(r) != report["request_sha256"] or _bytes(
        root / "native/model.inp"
    ) != render_contact_deck(r).encode("ascii"):
        raise CaseError("Contact request/deck identity mismatch.")
    log = _bytes(root / "native/solve.stdout.log").decode("ascii")
    if (
        "Job finished" not in log
        or "*ERROR" in log.upper()
        or not re.search(
            r"\bVersion\s+2\.23\b",
            _bytes(root / "native/version.stdout.log").decode("ascii"),
        )
    ):
        raise CaseError("Invalid contact native completion evidence.")
    result = contact_result(
        r,
        _bytes(root / "native/model.dat").decode("ascii"),
        _bytes(root / "native/model.sta").decode("ascii"),
    )
    stored = _json(_bytes(root / "result.json"), "contact result")
    if not result["passed"] or not _same_result(result, stored):
        raise CaseError("Contact fields/checks do not reproduce from native output.")
    return dict(directory=root, request=r, report=report, result=result)


class ContactReview:
    def __init__(self, directory):
        self.loaded = read_contact_run(directory)

    def fresh(self):
        return read_contact_run(
            self.loaded["directory"], expected_report=self.loaded["report"]
        )

    def export_csv(self, path):
        loaded = self.fresh()
        path = _outside(loaded["directory"], path)
        fields = [
            "step",
            "stage",
            "native_step",
            "increment",
            "pseudo_time",
            "approach_m",
            "state",
            "contact_points",
            "signed_gap_m",
            "contact_area_m2",
            "strain_energy_j",
            "penalty_energy_j",
        ]
        with Path(path).open("x", newline="", encoding="utf-8") as stream:
            writer = csv.writer(stream)
            writer.writerow(
                [
                    "request_sha256",
                    *fields,
                    "contact_force_right_x_n",
                    "actuator_force_x_n",
                    "minimum_pressure_pa",
                    "maximum_pressure_pa",
                    "max_check_utilization",
                ]
            )
            for row in loaded["result"]["frames"]:
                writer.writerow(
                    [
                        case_digest(loaded["request"]),
                        *[row[k] for k in fields],
                        row["contact_force_on_right_n"][0],
                        row["actuator_force_on_model_n"][0],
                        *row["pressure_range_pa"],
                        max(v["utilization"] for v in row["checks"].values()),
                    ]
                )
        return Path(path)

    def export_vtu(self, path, index):
        import pyvista as pv

        loaded = self.fresh()
        r = loaded["request"]
        frames = loaded["result"]["frames"]
        if type(index) is not int or not 0 <= index < len(frames):
            raise CaseError("Invalid contact frame.")
        path = Path(_outside(loaded["directory"], path))
        if path.suffix.lower() != ".vtu" or path.exists():
            raise CaseError("Choose a new .vtu output.")
        x, t = r.arrays()
        row = frames[index]
        grid = pv.UnstructuredGrid(
            np.c_[np.full(len(t), 10), t].ravel(), np.full(len(t), 24, np.uint8), x
        )
        grid.point_data["physical_displacement_m"] = row["displacement_m"]
        grid.cell_data["max_unaveraged_ip_von_mises_pa"] = np.max(
            row["ip_von_mises_pa"], axis=1
        )
        grid.cell_data["body_id"] = np.r_[
            np.zeros(len(r.left.tetrahedra), int), np.ones(len(r.right.tetrahedra), int)
        ]
        grid.field_data["request_sha256"] = [case_digest(r)]
        grid.field_data["pseudo_time"] = [row["pseudo_time"]]
        grid.save(path)
        return path
