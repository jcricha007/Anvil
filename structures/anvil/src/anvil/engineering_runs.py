"""Shared bounded native runs and solver-free checksummed engineering review."""

from datetime import datetime, timezone
import hashlib, json, math, os, re, shutil
from pathlib import Path, PurePosixPath
from uuid import uuid4
from .io import case_digest, write_json_record
from .models import CaseError, SolveError
from . import mystran_native as native


def new_run(request, root, prefix):
    folder = (
        Path(root)
        / f'{prefix}-{datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")}-{uuid4().hex[:8]}'
    ).resolve()
    folder.mkdir(parents=True, exist_ok=False)
    write_json_record(request, folder / "request.json")
    return folder


def seal_run(folder, report):
    files = [
        p
        for p in sorted(folder.rglob("*"))
        if p.is_file() and not p.is_symlink() and p.name != "run.json"
    ]
    report["files"] = {
        p.relative_to(folder).as_posix(): native._hash(p)
        for p in files
        if p.stat().st_size <= native.MAX_FILE_BYTES
    }
    report["oversize_artifacts"] = [
        p.relative_to(folder).as_posix()
        for p in files
        if p.stat().st_size > native.MAX_FILE_BYTES
    ]
    (folder / "run.json").write_text(
        json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )


def solve_structural(
    case, root="runs", *, executable=None, timeout_s=120, transfer_audit=None
):
    from .structural import validated_structure, render_structural_deck
    from .structural_results import structural_result
    from . import __version__

    c = validated_structure(case)
    if transfer_audit is not None:
        from .transfer import validate_transfer_audit

        validate_transfer_audit(transfer_audit, c)
    if not math.isfinite(timeout_s) or not 0 < timeout_s <= 3600:
        raise CaseError("Timeout must be positive and at most 3600 seconds.")
    binary = native._executable(executable)
    folder = new_run(c, root, "structural")
    if transfer_audit is not None:
        (folder / "transfer-audit.json").write_text(
            json.dumps(transfer_audit, indent=2, allow_nan=False) + "\n",
            encoding="utf-8",
        )
    work = folder / "native"
    work.mkdir()
    (work / "model.bdf").write_bytes(render_structural_deck(c).encode("ascii"))
    report = {
        "schema_version": "1.0",
        "kind": "structural_run",
        "request_sha256": case_digest(c),
        "application_version": __version__,
        "backend": "mystran",
        "backend_version": native.SUPPORTED_VERSION,
        "status": "failed",
        "passed": False,
        "native_solver_executed": False,
        "native_solver_completed": False,
        "executable_sha256": native._hash(binary),
        "timeout_s": timeout_s,
        "tolerance_relative": 5e-5,
    }
    try:
        native._execute([str(binary), "--version"], work, min(timeout_s, 10), "version")
        if not re.search(
            r"\bMYSTRAN\s+Version\s+19\.0\.0\b",
            native._text(work / "version.stdout.log"),
            re.I,
        ):
            raise SolveError("Structural recovery requires MYSTRAN 19.0.0.")
        native._execute(
            [str(binary), "model.bdf"],
            work,
            timeout_s,
            "solve",
            on_start=lambda: report.update(native_solver_executed=True),
        )
        f06 = native._output(work, "model.f06")
        text = (
            native._text(f06)
            + native._text(work / "solve.stdout.log")
            + native._text(work / "solve.stderr.log")
        )
        errors = [p for p in work.iterdir() if p.name.lower() == "model.err"]
        if len(errors) > 1:
            raise SolveError("Ambiguous native ERR files.")
        if errors:
            text += native._text(errors[0])
        if re.search(
            r"\*ERROR\b|PROCESSING TERMINATED|\b[1-9]\d*\s+FATAL MESSAGE", text, re.I
        ):
            raise SolveError("Fatal structural diagnostics.")
        if native._hash(binary) != report["executable_sha256"]:
            raise SolveError("Native executable changed during the run.")
        report["native_solver_completed"] = True
        nodal = native.read_nodal_f06(f06, len(c.nodes))
        result = structural_result(c, nodal, f06)
        (folder / "result.json").write_text(
            json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8"
        )
        report["checks"] = result["checks"]
        report["passed"] = all(v <= 5e-5 for v in result["checks"].values())
        report["status"] = "verified" if report["passed"] else "physical_checks_failed"
        if not report["passed"]:
            raise SolveError("Native structural solution failed physical checks.")
    except (OSError, ValueError, SolveError) as exc:
        report["error"] = str(exc)
        raise native.NativeCheckError(str(exc), folder) from exc
    finally:
        seal_run(folder, report)
    return folder


def read_engineering_run(path):
    from .beam_archives import _bytes, _json, _same
    from .structural import StructuralCase

    root = Path(path).resolve(strict=True)
    if root.is_file():
        if root.name != "run.json":
            raise CaseError("Choose an engineering run folder or run.json.")
        root = root.parent
    report = _json(_bytes(root / "run.json", 128 * 1024), "run.json")
    if (
        report.get("schema_version") != "1.0"
        or report.get("status") != "verified"
        or report.get("passed") is not True
        or report.get("native_solver_executed") is not True
        or report.get("native_solver_completed") is not True
        or report.get("oversize_artifacts") != []
    ):
        raise CaseError("Only complete verified native engineering runs can be opened.")
    expected = {
        "structural_run": ("mystran", "19.0.0", 5e-5),
        "thermal_run": ("elmer", "26.2", 1e-6),
    }.get(report.get("kind"))
    if (
        expected is None
        or (
            report.get("backend"),
            report.get("backend_version"),
            report.get("tolerance_relative"),
        )
        != expected
        or "error" in report
    ):
        raise CaseError("Unexpected native backend/version/tolerance.")
    if not isinstance(report.get("executable_sha256"), str) or not re.fullmatch(
        "[0-9a-f]{64}", report["executable_sha256"]
    ):
        raise CaseError("Missing executable identity.")
    files = report.get("files", {})
    if (
        not isinstance(files, dict)
        or not {"request.json", "result.json"} <= files.keys()
        or len(files) > 256
    ):
        raise CaseError("Invalid engineering run file inventory.")
    total = 0
    payloads = {}
    for name, digest in files.items():
        parts = PurePosixPath(name).parts
        if (
            name != "/".join(parts)
            or not 1 <= len(parts) <= 3
            or any(not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", v) for v in parts)
            or (not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest))
        ):
            raise CaseError("Unsafe engineering payload path/hash.")
        current = root
        for part in parts:
            current = current / part
            if current.is_symlink():
                raise CaseError("Linked engineering payload is not allowed.")
        raw = _bytes(current)
        total += len(raw)
        if total > native.MAX_WORK_BYTES or hashlib.sha256(raw).hexdigest() != digest:
            raise CaseError("Engineering run checksum or size mismatch.")
        if name in ["request.json", "result.json"]:
            payloads[name] = _json(raw, name)
    version = (
        _bytes(root / "native/version.stdout.log").decode("ascii")
        if "native/version.stdout.log" in files
        else ""
    )
    pattern = (
        r"\bMYSTRAN\s+Version\s+19\.0\.0\b"
        if report["kind"] == "structural_run"
        else r"Version:\s*26\.2(?:\D|$)"
    )
    if not re.search(pattern, version, re.I):
        raise CaseError("Native version probe does not match the run.")
    request = payloads["request.json"]
    result = payloads["result.json"]
    if report.get("kind") == "structural_run":
        from .structural_results import structural_result

        model = StructuralCase.model_validate(request)
        names = [name for name in files if name.lower() == "native/model.f06"]
        if len(names) != 1:
            raise CaseError("Missing native structural F06.")
        from .structural import render_structural_deck

        if "native/model.bdf" not in files or _bytes(
            root / "native/model.bdf"
        ) != render_structural_deck(model).encode("ascii"):
            raise CaseError("Structural deck differs from request.")
        f06 = root / names[0]
        computed = structural_result(
            model, native.read_nodal_f06(f06, len(model.nodes)), f06
        )
    elif report.get("kind") == "thermal_run":
        from .thermal import (
            ThermalCase,
            validate_thermal_result,
            read_thermal_vtu,
            ELMER_SOURCE_COMMIT,
        )

        model = ThermalCase.model_validate(request)
        import tempfile
        from .thermal import write_elmer_input

        with tempfile.TemporaryDirectory() as temporary:
            expected_root = Path(temporary)
            write_elmer_input(model, expected_root)
            for expected_file in expected_root.rglob("*"):
                if expected_file.is_file():
                    name = (
                        "native/" + expected_file.relative_to(expected_root).as_posix()
                    )
                    if (
                        name not in files
                        or _bytes(root / name) != expected_file.read_bytes()
                    ):
                        raise CaseError(
                            "Elmer native inputs differ from the thermal request."
                        )
        names = [
            name
            for name in files
            if name.startswith("native/") and name.endswith(".vtu")
        ]
        if len(names) != 1 or report.get("source_commit") != ELMER_SOURCE_COMMIT:
            raise CaseError("Missing native thermal provenance.")
        computed = validate_thermal_result(
            model,
            read_thermal_vtu(root / names[0], model.mesh, mechanical=model.mechanical),
        )
    else:
        raise CaseError("Unsupported engineering run kind.")
    if (
        case_digest(model) != report.get("request_sha256")
        or not _same(computed, result, absolute=1e-12)
        or not _same(report.get("checks"), result.get("checks"), absolute=1e-12)
        or not all(
            v <= report.get("tolerance_relative", 0) for v in result["checks"].values()
        )
    ):
        raise CaseError("Engineering result/provenance/checks do not reproduce.")
    audit = None
    if "transfer-audit.json" in files:
        from .transfer import validate_transfer_audit

        if report["kind"] != "structural_run":
            raise CaseError("Unexpected thermal transfer audit.")
        audit = _json(_bytes(root / "transfer-audit.json"), "transfer-audit.json")
        validate_transfer_audit(audit, model)
    return {
        "directory": root,
        "request": model,
        "result": result,
        "report": report,
        "transfer_audit": audit,
    }


def copy_engineering_run(source, root):
    from .beam_archives import _bytes

    loaded = read_engineering_run(source)
    parent = Path(root).resolve()
    if parent.is_relative_to(loaded["directory"]):
        raise CaseError("Copy outside the verified source folder.")
    parent.mkdir(parents=True, exist_ok=True)
    import tempfile

    target = parent / f"engineering-copy-{uuid4().hex}"
    with tempfile.TemporaryDirectory(prefix=".engineering-", dir=parent) as temporary:
        stage = Path(temporary)
        for name in [*loaded["report"]["files"], "run.json"]:
            path = stage / name
            path.parent.mkdir(parents=True, exist_ok=True)
            raw = _bytes(
                loaded["directory"] / name,
                128 * 1024 if name == "run.json" else native.MAX_FILE_BYTES,
            )
            if (
                name != "run.json"
                and hashlib.sha256(raw).hexdigest() != loaded["report"]["files"][name]
            ):
                raise CaseError("Source changed during engineering copy.")
            path.write_bytes(raw)
        read_engineering_run(stage)
        if target.exists():
            raise CaseError("Copy destination already exists.")
        stage.rename(target)
    return target


def export_engineering_csv(source, root):
    """Write plain SI node/element tables outside an immutable verified archive."""
    import csv

    loaded = read_engineering_run(source)
    parent = Path(root).resolve()
    if parent.is_relative_to(loaded["directory"]):
        raise CaseError("Export tables outside the verified run folder.")
    folder = parent / f"engineering-csv-{uuid4().hex[:10]}"
    folder.mkdir(parents=True, exist_ok=False)
    c = loaded["request"]
    r = loaded["result"]

    def write(name, header, rows):
        with (folder / name).open("w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(header)
            writer.writerows(rows)

    if loaded["report"]["kind"] == "thermal_run":
        u = r.get("displacement_m", [(0, 0)] * len(c.mesh.nodes))
        reactions = r.get("reaction_n", [(0, 0)] * len(c.mesh.nodes))
        write(
            "nodes.csv",
            [
                "node",
                "x_m",
                "y_m",
                "temperature_k",
                "thermal_reaction_w",
                "ux_m",
                "uy_m",
                "rx_n",
                "ry_n",
            ],
            [
                [i, *xy, T, q, *d, *f]
                for i, (xy, T, q, d, f) in enumerate(
                    zip(
                        c.mesh.nodes,
                        r["temperature_k"],
                        r["thermal_reaction_w"],
                        u,
                        reactions,
                    )
                )
            ],
        )
        stress = r.get("element_stress_pa", [(0, 0, 0)] * len(c.mesh.triangles))
        write(
            "elements.csv",
            [
                "element",
                "n0",
                "n1",
                "n2",
                "qx_w_m2",
                "qy_w_m2",
                "sxx_pa",
                "syy_pa",
                "txy_pa",
            ],
            [
                [i, *tri, *q, *s]
                for i, (tri, q, s) in enumerate(
                    zip(c.mesh.triangles, r["element_heat_flux_w_m2"], stress)
                )
            ],
        )
    else:
        write(
            "nodes.csv",
            [
                "node",
                "x_m",
                "y_m",
                "ux_m",
                "uy_m",
                "uz_m",
                "rx_rad",
                "ry_rad",
                "rz_rad",
                "reaction_fx_n",
                "reaction_fy_n",
                "reaction_fz_n",
                "reaction_mx_nm",
                "reaction_my_nm",
                "reaction_mz_nm",
            ],
            [
                [i, *xy, *u, *f]
                for i, (xy, u, f) in enumerate(
                    zip(c.nodes, r["displacement_6dof"], r["spc_force_6dof"])
                )
            ],
        )
        if c.kind == "frame2d":
            write(
                "elements.csv",
                [
                    "element",
                    "n0",
                    "n1",
                    *r["element_fields"]["force_columns"],
                    *[
                        f"sigma_{end}_{corner}_pa"
                        for end in ["A", "B"]
                        for corner in ["C", "D", "E", "F"]
                    ],
                ],
                [
                    [i, *m.nodes, *f, *s[0], *s[1]]
                    for i, (m, f, s) in enumerate(
                        zip(
                            c.members,
                            r["element_fields"]["engineering_forces"],
                            r["normal_stress_pa"],
                        )
                    )
                ],
            )
        else:
            write(
                "elements.csv",
                [
                    "element",
                    "n0",
                    "n1",
                    "n2",
                    "face",
                    "sxx_pa",
                    "syy_pa",
                    "txy_pa",
                    "exx",
                    "eyy",
                    "gamma_xy",
                ],
                [
                    [i, *tri, j, *s[j], *e[j]]
                    for i, (tri, s, e) in enumerate(
                        zip(
                            c.triangles,
                            r["stress_fibers_global_pa"],
                            r["strain_fibers_global"],
                        )
                    )
                    for j in range(2)
                ],
            )
    return folder
