"""Case persistence and portable, traceable run exports (no GUI dependencies)."""

import csv
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
from stat import S_IMODE, S_ISREG, S_IWUSR, S_IWGRP, S_IWOTH
from tempfile import NamedTemporaryFile
from uuid import uuid4

from .models import AnalysisCase, AnalysisResult, CaseError


def case_digest(case: AnalysisCase) -> str:
    content = json.dumps(case.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def read_utf8_text(path: str | Path) -> str:
    try:
        return Path(path).read_text(encoding="utf-8-sig")
    except IsADirectoryError as exc:
        raise CaseError(f"{path}: expected a file, but received a directory.") from exc
    except PermissionError as exc:
        # Windows can return EACCES when a directory is passed to open().
        if Path(path).is_dir():
            raise CaseError(f"{path}: expected a file, but received a directory.") from exc
        raise
    except UnicodeDecodeError as exc:
        raise CaseError(f"{path}: expected UTF-8 text. Save the file as UTF-8 and try again.") from exc


def read_case(path: str | Path) -> AnalysisCase:
    return AnalysisCase.model_validate_json(read_utf8_text(path))


def write_case(case: AnalysisCase, path: str | Path, *, overwrite=False) -> Path:
    return write_json_record(case, path, overwrite=overwrite)


def write_json_record(record, path: str | Path, *, overwrite=False) -> Path:
    path = Path(path)
    if not overwrite and path.exists():
        raise FileExistsError(path)
    payload = (record.model_dump_json(indent=2) + "\n").encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    if not overwrite:
        with path.open("xb") as stream:
            stream.write(payload)
        return path
    # Stage beside the resolved destination so replacement is on one filesystem
    # and a user-selected symlink, if present, still updates its target.
    destination = path.resolve()
    try:
        old_mode = destination.stat().st_mode
    except FileNotFoundError:
        old_mode = None
    if old_mode is not None:
        if not S_ISREG(old_mode):
            raise OSError(f"Cannot overwrite a non-regular file: {path}")
        if not old_mode & (S_IWUSR | S_IWGRP | S_IWOTH):
            raise PermissionError(f"Cannot overwrite a read-only file: {path}")
        # Replacement itself only needs directory access on POSIX. Check that
        # the destination can be opened for write without truncating it.
        os.close(os.open(destination, os.O_WRONLY))
    staged = None
    try:
        with NamedTemporaryFile(dir=destination.parent, prefix=".anvil-save-",
                                suffix=".tmp", delete=False) as stream:
            staged = Path(stream.name)
            stream.write(payload)
        if old_mode is not None:
            staged.chmod(S_IMODE(old_mode))
        staged.replace(destination)
    except BaseException as exc:
        if staged is not None:
            try:
                staged.unlink(missing_ok=True)
            except OSError as cleanup_error:
                exc.add_note(f"Could not remove staged save {staged}: {cleanup_error}")
        raise
    return path


def export_run(case: AnalysisCase, result: AnalysisResult, root: str | Path, *,
               support_exclusion_distance_m: float | None = None, mesh_project=None) -> Path:
    """Always creates a unique child folder; never overwrites a prior analysis."""
    from .reporting import summarize_result
    summary = summarize_result(case, result, support_exclusion_distance_m=support_exclusion_distance_m)
    if mesh_project is not None:
        from .regions import MeshProject, build_region_case
        mesh_project = MeshProject.model_validate(mesh_project.model_dump())
        if case_digest(build_region_case(mesh_project)) != result.case_sha256:
            raise CaseError("Mesh project assignments do not match the solved case; rebuild and solve before exporting.")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    folder = Path(root)/f"{stamp}-{uuid4().hex[:8]}"
    folder.mkdir(parents=True, exist_ok=False)
    write_case(case, folder/"case.json")
    (folder/"result.json").write_text(result.model_dump_json(indent=2) + "\n", encoding="utf-8")
    (folder/"summary.json").write_text(summary.model_dump_json(indent=2) + "\n", encoding="utf-8")
    if mesh_project is not None:
        write_json_record(mesh_project, folder/"mesh-project.json")
    with (folder/"nodes.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["node", "x_m", "y_m", "ux_m", "uy_m", "rx_n", "ry_n"])
        for i, (xy, uv, rf) in enumerate(zip(case.nodes, result.displacement_m, result.reaction_n)):
            writer.writerow([i, *xy, *uv, *rf])
    with (folder/"elements.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["element", "n0", "n1", "n2", "exx", "eyy", "gamma_xy", "sxx_pa", "syy_pa", "txy_pa", "von_mises_pa"])
        for i, tri in enumerate(case.triangles):
            writer.writerow([i, *tri, *result.element_strain[i], *result.element_stress_pa[i], result.element_von_mises_pa[i]])
    manifest = {"schema_version": "1.0", "created_utc": stamp, "case_sha256": result.case_sha256,
                "application_version": result.application_version, "backend": result.backend,
                "backend_version": result.backend_version, "files": {}}
    names = ["case.json", "result.json", "summary.json", "nodes.csv", "elements.csv"]
    if mesh_project is not None:
        names.append("mesh-project.json")
    for name in names:
        manifest["files"][name] = hashlib.sha256((folder/name).read_bytes()).hexdigest()
    (folder/"manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return folder


def export_study(run, root: str | Path) -> Path:
    """Archive each completed mesh with its inputs, results and checksums."""
    from .cases import PlateDefinition
    from .reporting import require_matching_result
    from .studies import StudyLevel, StudyResult, make_study_level
    report = StudyResult.model_validate(run.report.model_dump())
    if len(report.levels) != len(run.cases) or len(run.cases) != len(run.results):
        raise CaseError("Study level, case and result counts do not match.")
    # Validate every association before creating any output directory.
    for index, (row, case, result) in enumerate(zip(report.levels, run.cases, run.results)):
        require_matching_result(case, result)
        nx, ny = report.request.plate.nx*2**index, report.request.plate.ny*2**index
        expected = PlateDefinition.model_validate(dict(report.request.plate.model_dump(), nx=nx, ny=ny)).to_case()
        if (row.level != index + 1 or row.nx != nx or row.ny != ny or
            row.case_sha256 != case_digest(expected) or row.case_sha256 != result.case_sha256):
            raise CaseError("Study rows or recipe do not match the completed cases.")
        expected_row = make_study_level(report.request, index, case, result, report.levels[index - 1] if index else None)
        if row != expected_row:
            raise CaseError("Study row values do not match the archived results.")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    folder = Path(root)/f"study-{stamp}-{uuid4().hex[:8]}"
    folder.mkdir(parents=True, exist_ok=False)
    (folder/"study.json").write_text(report.model_dump_json(indent=2) + "\n", encoding="utf-8")
    with (folder/"study.csv").open("w", newline="", encoding="utf-8") as stream:
        fields = list(StudyLevel.model_fields)
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(row.model_dump() for row in report.levels)
    index = []
    for row, case, result in zip(report.levels, run.cases, run.results):
        child = export_run(case, result, folder/"levels",
                           support_exclusion_distance_m=report.request.support_exclusion_distance_m)
        index.append({"level": row.level, "backend": row.backend, "backend_version": row.backend_version, "case_sha256": row.case_sha256,
                      "directory": child.relative_to(folder).as_posix()})
    (folder/"levels.json").write_text(json.dumps(index, indent=2) + "\n", encoding="utf-8")
    checksums = {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                 for p in sorted(folder.rglob("*")) if p.is_file()}
    manifest = {"schema_version": "1.0", "created_utc": stamp, "application_version": report.application_version,
                "stop_reason": report.stop_reason, "backend": report.request.backend,
                "backend_version": report.levels[0].backend_version if report.levels else None, "files": checksums}
    (folder/"manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return folder


def export_project_study(run, root: str | Path) -> Path:
    """Archive verified imported projects, all solves and refinement lineage."""
    from .project_studies import ProjectStudyLevel, ProjectStudyResult, make_project_study_level
    from .refinement import refine_project
    from .regions import build_region_case, MeshProject
    from .reporting import require_matching_result
    report = ProjectStudyResult.model_validate(run.report.model_dump())
    n = len(report.levels)
    if not (len(run.projects) == len(run.cases) == len(run.results) == n) or len(run.refinements) != max(n-1, 0):
        raise CaseError("Project study level/project/case/result/refinement counts do not match.")
    expected = report.request.project
    projects = []
    for i, (row, project, case, result) in enumerate(zip(report.levels, run.projects, run.cases, run.results)):
        project = MeshProject.model_validate(project.model_dump())
        if i:
            expected, mapping = refine_project(expected)
            if mapping != run.refinements[i-1]:
                raise CaseError("Refinement lineage does not match the archived projects.")
        if project != expected or case_digest(build_region_case(project)) != result.case_sha256:
            raise CaseError("Project study recipe or assignments do not match the solved cases.")
        require_matching_result(case, result)
        if row != make_project_study_level(report.request, i, project, case, result, report.levels[i-1] if i else None):
            raise CaseError("Project study rows do not match the archived results.")
        projects.append(project)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    folder = Path(root)/f"project-study-{stamp}-{uuid4().hex[:8]}"
    folder.mkdir(parents=True, exist_ok=False)
    write_json_record(report, folder/"project-study.json")
    # Keep a directly reopenable base project even if cancelled before any solve.
    write_json_record(report.request.project, folder/"base-project.json")
    with (folder/"study.csv").open("w", newline="", encoding="utf-8") as stream:
        fields = list(ProjectStudyLevel.model_fields)
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(row.model_dump() for row in report.levels)
    index = []
    for i, (project, case, result) in enumerate(zip(projects, run.cases, run.results)):
        child = export_run(case, result, folder/"levels", mesh_project=project,
                           support_exclusion_distance_m=report.request.support_exclusion_distance_m)
        lineage = None
        if i:
            lineage = f"refinements/level-{i+1:03d}.json"
            write_json_record(run.refinements[i-1], folder/lineage)
        index.append({"level": i+1, "backend": result.backend, "backend_version": result.backend_version, "case_sha256": result.case_sha256,
                      "directory": child.relative_to(folder).as_posix(), "refinement": lineage})
    (folder/"levels.json").write_text(json.dumps(index, indent=2) + "\n", encoding="utf-8")
    checksums = {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                 for p in sorted(folder.rglob("*")) if p.is_file()}
    manifest = {"schema_version": "1.0", "created_utc": stamp, "application_version": report.application_version,
                "stop_reason": report.stop_reason, "backend": report.request.backend,
                "backend_version": report.levels[0].backend_version if report.levels else None, "files": checksums}
    (folder/"manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return folder
