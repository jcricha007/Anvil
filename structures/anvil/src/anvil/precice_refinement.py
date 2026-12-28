"""Check a declared quasi-static refinement plan against retained preCICE summaries."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import stat
from typing import Annotated, Literal

from pydantic import Field, StrictInt

from .models import Record

MAX_SUMMARY_BYTES = 256 * 1024
Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
Positive = Annotated[float, Field(strict=True, gt=0)]
Nonnegative = Annotated[float, Field(strict=True, ge=0)]
Scalar = Annotated[float, Field(strict=True)]
Vector = tuple[Scalar, Scalar, Scalar]


class Resolution(Record):
    # The reviewer supplies comparable, consistently defined characteristic h
    # values and captures the two exact mesh identities separately.
    fluid_h_m: Positive
    solid_h_m: Positive
    fluid_cells: StrictInt = Field(gt=0)
    solid_cells: StrictInt = Field(gt=0)
    fluid_mesh_sha256: Digest
    solid_mesh_sha256: Digest


class CouplingTolerance(Record):
    relative: Positive
    absolute_displacement_m: Positive
    absolute_force_n: Positive


class Monitors(Record):
    maximum_displacement_m: Nonnegative
    net_force_n: Vector
    net_moment_nm: Vector


class Level(Record):
    conditions_sha256: Digest
    monitor_definition_sha256: Digest
    run_summary_sha256: Digest
    resolution: Resolution
    coupling_tolerance: CouplingTolerance
    monitors: Monitors


class DriftLimits(Record):
    displacement_m: Positive
    force_n: Positive
    moment_nm: Positive


class RefinementPlan(Record):
    format: Literal["anvil-precice-refinement-review"]
    schema_version: Literal["1.0"]
    minimum_h_ratio: float = Field(strict=True, gt=1, le=10)
    mesh_drift_limits: DriftLimits
    tolerance_drift_limits: DriftLimits
    levels: list[Level] = Field(min_length=3, max_length=6)
    tighter_tolerance: Level


class EquilibriumChecks(Record):
    passed: Literal[True]
    displacement_mismatch_m: Nonnegative
    force_mismatch_n: Nonnegative
    displacement_limit_m: Positive
    force_limit_n: Positive


def _pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError(f"Duplicate JSON field: {key}")
        result[key] = value
    return result


def _read(path: Path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_SUMMARY_BYTES:
        raise ValueError(f"Expected a bounded regular file: {path.name}")
    with path.open("rb") as stream:
        raw = stream.read(MAX_SUMMARY_BYTES + 1)
    if len(raw) > MAX_SUMMARY_BYTES:
        raise ValueError(f"Input exceeded size bound: {path.name}")
    return hashlib.sha256(raw).hexdigest(), json.loads(raw, object_pairs_hook=_pairs)


def _admit_summary(path, expected_digest):
    actual, report = _read(path)
    if actual != expected_digest:
        raise ValueError(f"Summary digest mismatch: {path.name}")
    if (type(report) is not dict or report.get("format") != "anvil-fsi-run"
            or type(report.get("schema_version")) is not int or report["schema_version"] != 1
            or report.get("status") != "equilibrium_checks_passed"
            or report.get("native_pair_qualification") != "experimental"
            or report.get("passed") is not True):
        raise ValueError(f"Expected a passed experimental equilibrium summary: {path.name}")
    checks = report.get("checks")
    if type(checks) is not dict or checks.get("passed") is not True:
        raise ValueError(f"Missing passing equilibrium checks: {path.name}")
    checks = EquilibriumChecks.model_validate(checks)
    if (checks.displacement_mismatch_m > checks.displacement_limit_m
            or checks.force_mismatch_n > checks.force_limit_n):
        raise ValueError(f"Equilibrium mismatch exceeds its recorded limit: {path.name}")
    return report


def _drift(left, right, limits):
    delta = {
        "displacement_m": abs(left.maximum_displacement_m - right.maximum_displacement_m),
        "force_n": math.dist(left.net_force_n, right.net_force_n),
        "moment_nm": math.dist(left.net_moment_nm, right.net_moment_nm),
    }
    if not all(map(math.isfinite, delta.values())):
        raise ValueError("A monitor difference is not finite.")
    return {key: {"observed": value, "allowed": getattr(limits, key),
                  "within_limit": value <= getattr(limits, key)}
            for key, value in delta.items()}


_TOLERANCE_FIELDS = {"relative_tolerance", "displacement_absolute_m", "force_absolute_n"}
_EXECUTABLE_KEYS = {"su2_cfd", "su2_def", "calculix"}


def _archive_controls(archive, settings):
    from whisper.captured_project_setup import _read as captured_read

    def read_object(name):
        content = json.loads(captured_read(archive / name, MAX_SUMMARY_BYTES), object_pairs_hook=_pairs)
        if not isinstance(content, dict) or not content:
            raise ValueError(f"Expected retained archive controls: {archive.name}/{name}")
        return content

    pins = read_object("runtime-pins.json")
    if set(pins) != _EXECUTABLE_KEYS or not all(
        isinstance(value, str) and len(value) == 64 and set(value) <= set("0123456789abcdef")
        for value in pins.values()
    ):
        raise ValueError(f"Expected retained native executable digests: {archive.name}")
    recipe = read_object("recipe.json")
    return {
        "native executable digests": pins,
        "CFD solver recipe": recipe,
        "non-tolerance coupling settings": settings.model_dump(mode="json", exclude=_TOLERANCE_FIELDS),
    }


def _verify_archive_parameters(archive, level):
    from .fsi_coupling import FSISettings
    from .fsi_native import tetra_mesh
    from .io import case_digest
    from .solids import SolidCase
    from whisper.captured_project_setup import _read as captured_read

    settings = FSISettings.model_validate_json(captured_read(archive / "settings.json", MAX_SUMMARY_BYTES))
    declared = level.coupling_tolerance
    if (settings.relative_tolerance, settings.displacement_absolute_m, settings.force_absolute_n) != (
            declared.relative, declared.absolute_displacement_m, declared.absolute_force_n):
        raise ValueError(f"Archive coupling tolerances differ from plan: {archive.name}")
    fluid = captured_read(archive / "cfd/source/inputs/mesh.su2", 32 * 1024**2)
    raw = captured_read(archive / "solid-case.json", 16 * 1024**2)
    solid = SolidCase.model_validate_json(raw).mesh
    mesh = level.resolution
    if (hashlib.sha256(fluid).hexdigest(), len(tetra_mesh(fluid)[1]),
            case_digest(solid), len(solid.tetrahedra)) != (
            mesh.fluid_mesh_sha256, mesh.fluid_cells, mesh.solid_mesh_sha256, mesh.solid_cells):
        raise ValueError(f"Archive mesh identities or cell counts differ from plan: {archive.name}")
    return _archive_controls(archive, settings)


def review(plan_path: Path, summary_dir: Path, *, archive_directory: Path | None = None) -> dict:
    """Calculate declared sensitivity, optionally checking full retained solver archives."""
    if archive_directory is not None:
        archive_directory = Path(archive_directory)
        from whisper.captured_project_setup import _no_link_path

        _no_link_path(archive_directory)
        if not archive_directory.is_dir():
            raise ValueError("Expected a directory of retained full archives.")
    plan_sha, data = _read(Path(plan_path))
    plan = RefinementPlan.model_validate(data)
    finer = plan.tighter_tolerance
    levels = [*plan.levels, finer]
    base = levels[0]
    if any((v.conditions_sha256, v.monitor_definition_sha256) !=
           (base.conditions_sha256, base.monitor_definition_sha256) for v in levels):
        raise ValueError("Changed physical conditions or monitor definitions between runs.")
    digests = [level.run_summary_sha256 for level in levels]
    if len(set(digests)) != len(digests):
        raise ValueError("Each level needs a distinct retained run summary.")
    if any(v.coupling_tolerance != base.coupling_tolerance for v in plan.levels):
        raise ValueError("Mesh series must use the same coupling tolerances.")
    mesh = [level.resolution for level in plan.levels]
    if any(len({getattr(r, field) for r in mesh}) != len(mesh)
           for field in ("fluid_mesh_sha256", "solid_mesh_sha256")):
        raise ValueError("Both mesh identities must change at every refinement level.")
    for coarse, fine in zip(mesh, mesh[1:]):
        if (fine.fluid_h_m > coarse.fluid_h_m / plan.minimum_h_ratio
                or fine.solid_h_m > coarse.solid_h_m / plan.minimum_h_ratio
                or fine.fluid_cells <= coarse.fluid_cells
                or fine.solid_cells <= coarse.solid_cells):
            raise ValueError("Both meshes must refine by the declared h ratio and increase cell counts.")
    if finer.resolution != mesh[-1]:
        raise ValueError("Tolerance rerun must retain the exact finest spatial meshes.")
    if any(value >= getattr(base.coupling_tolerance, field)
           for field, value in finer.coupling_tolerance.model_dump().items()):
        raise ValueError("Tolerance rerun must tighten all three declared tolerances.")
    root = Path(summary_dir)
    if root.is_symlink() or not root.is_dir():
        raise ValueError("Expected a retained summary directory.")
    for name, expected in (("conditions.json", base.conditions_sha256),
                           ("monitor-definition.json", base.monitor_definition_sha256)):
        actual, definition = _read(root / name)
        if actual != expected or type(definition) is not dict or not definition:
            raise ValueError(f"Expected a retained, matching declaration: {name}")
    baseline_controls = None
    for index, sha in enumerate(digests, 1):
        name = f"level-{index:02}.json" if index <= len(mesh) else "tighter-tolerance.json"
        summary = _admit_summary(root / name, sha)
        if archive_directory is not None:
            from .fsi_coupling import read_fsi_run
            archive = archive_directory / Path(name).stem
            _no_link_path(archive)
            if not archive.is_dir():
                raise ValueError(f"Missing full archive for {name}")
            retained = archive / "run.json"
            if _read(retained)[0] != sha:
                raise ValueError(f"Full archive does not match summary: {name}")
            if read_fsi_run(archive) != summary or _read(retained)[0] != sha:
                raise ValueError(f"Full native archive did not replay: {name}")
            controls = _verify_archive_parameters(archive, levels[index - 1])
            if baseline_controls is None:
                baseline_controls = controls
            else:
                for key in baseline_controls:
                    if controls[key] != baseline_controls[key]:
                        raise ValueError(f"Archive changed {key}: {archive.name}")

    # Require both finest consecutive mesh differences; a coincidental agreement
    # of only the final pair is insufficient. Report earlier differences too.
    mesh_steps = [_drift(a.monitors, b.monitors, plan.mesh_drift_limits)
                  for a, b in zip(plan.levels, plan.levels[1:])]
    tolerance_step = _drift(plan.levels[-1].monitors, finer.monitors, plan.tolerance_drift_limits)
    passed = all(row["within_limit"]
                 for step in [*mesh_steps[-2:], tolerance_step] for row in step.values())
    return {
        "format": "anvil-precice-refinement-report",
        "schema_version": "1.0",
        "status": "within_declared_limits" if passed else "exceeds_declared_limits",
        "native_archive_replay": ("passed" if archive_directory is not None else "not_performed"),
        "engineering_qualification": "not_assessed",
        "plan_sha256": plan_sha,
        "summary_sha256": digests,
        "conditions_sha256": base.conditions_sha256,
        "monitor_definition_sha256": base.monitor_definition_sha256,
        "mesh_levels": [value.model_dump(mode="json") for value in mesh],
        "mesh_steps": mesh_steps,
        "tolerance_step": tolerance_step,
        "scope": "Reviewer-declared monitored values and conditions. "
                 "This gate does not establish order of accuracy or physical validation.",
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("summary_directory", type=Path)
    parser.add_argument("--archive-directory", type=Path,
                        help="also independently replay the matching full native archives")
    args = parser.parse_args(argv)
    try:
        result = review(args.plan, args.summary_directory, archive_directory=args.archive_directory)
    except (ValueError, OSError, ImportError, RecursionError) as exc:
        parser.exit(2, f"Refinement review refused: {exc}\n")
    print(json.dumps(result, indent=2, allow_nan=False))
    return 0 if result["status"] == "within_declared_limits" else 1


if __name__ == "__main__":
    raise SystemExit(main())
