"""Experimental adapter for user-prepared nTop Automate export notebooks.

The licensed external runtime executes the notebook. ANVIL neither interprets
native implicit geometry nor invents an export graph for an arbitrary notebook.
"""

import copy
import json
import os
import re
import shutil
from pathlib import Path
from .models import CaseError, SolveError

EXPORT_SUFFIXES = {
    ".step",
    ".stp",
    ".iges",
    ".igs",
    ".brep",
    ".inp",
    ".msh",
    ".vtu",
    ".stl",
    ".obj",
    ".ply",
    ".3mf",
}


def _export_name(name):
    if (
        not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,100}", name)
        or Path(name).suffix.lower() not in EXPORT_SUFFIXES
    ):
        raise CaseError(
            "Choose a simple supported export filename such as export.inp or export.step."
        )
    return name


def _inputs(request):
    if request.ntop_input_json:
        path = Path(request.ntop_input_json).expanduser()
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 1024**2:
            raise CaseError("Choose a regular nTop input JSON template up to 1 MiB.")
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    else:
        value = {
            "inputs": [{"name": request.ntop_export_input, "type": "text", "value": ""}]
        }
    if (
        not isinstance(value, dict)
        or not isinstance(value.get("inputs"), list)
        or len(value["inputs"]) > 512
    ):
        raise CaseError("nTop JSON must contain an inputs list of at most 512 entries.")
    entries = value["inputs"]
    if any(
        not isinstance(v, dict) or not isinstance(v.get("name"), str) for v in entries
    ):
        raise CaseError("Each nTop input must have a name.")
    names = [v["name"] for v in entries]
    if len(set(names)) != len(names):
        raise CaseError("Duplicate nTop input names are ambiguous.")
    match = [v for v in entries if v["name"] == request.ntop_export_input]
    if (
        len(match) != 1
        or match[0].get("type") != "text"
        or "value" not in match[0]
        or "values" in match[0]
    ):
        raise CaseError(
            "Expose the export filename as one Text notebook input with the configured name and a JSON value field."
        )
    return copy.deepcopy(value)


def convert_ntop(request, output="runs", *, cancel_event=None):
    from .interchange import InterchangeRequest
    from .engineering_runs import new_run, seal_run
    from .native_workspace import native_workspace
    from .mystran_native import _execute, _hash, NativeCheckError

    request = InterchangeRequest.model_validate(request)
    if request.mode != "ntop":
        raise CaseError("nTop export requires an ntop interchange request.")
    name = _export_name(request.ntop_export_name)
    template = _inputs(request)
    source = Path(request.source).expanduser()
    if (
        source.is_symlink()
        or not source.is_file()
        or source.suffix.lower() != ".ntop"
        or source.stat().st_size > 64 * 1024**2
    ):
        raise CaseError("Choose a self-contained prepared .ntop notebook up to 64 MiB.")
    selected = (
        request.ntop_executable
        or os.environ.get("ANVIL_NTOP_EXECUTABLE")
        or shutil.which("ntopcl")
    )
    if not selected or not Path(selected).expanduser().is_file():
        raise CaseError(
            "Select an installed licensed nTop Automate executable or set ANVIL_NTOP_EXECUTABLE."
        )
    executable = Path(selected).expanduser().resolve()
    source = source.resolve()
    before = _hash(source)
    folder = new_run(request, output, "ntop-export")
    report = {
        "schema_version": "1.0",
        "kind": "ntop_export",
        "passed": False,
        "source_sha256": before,
        "export_name": name,
        "executable_sha256": _hash(executable),
        "qualification": "experimental_native_acceptance_required",
    }
    try:
        (folder / "source.ntop").write_bytes(source.read_bytes())
        (folder / "input-template.json").write_text(
            json.dumps(template, indent=2, allow_nan=False) + "\n", encoding="utf-8"
        )
        with native_workspace(
            folder, report, root_env="ANVIL_NTOP_WORK_ROOT", directory_name="anvil-ntop"
        ) as work:
            if work != folder:
                shutil.copyfile(folder / "source.ntop", work / "source.ntop")
                shutil.copyfile(folder / "request.json", work / "request.json")
            inputs = copy.deepcopy(template)
            for entry in inputs["inputs"]:
                if entry["name"] == request.ntop_export_input:
                    entry["value"] = str(work / name)
            (work / "inputs.json").write_text(
                json.dumps(inputs, indent=2, allow_nan=False) + "\n", encoding="utf-8"
            )
            # No save, trust-bypass, credential or shell options are added.
            _execute(
                [
                    str(executable),
                    "-j",
                    str(work / "inputs.json"),
                    "-o",
                    str(work / "ntop-results.json"),
                    str(work / "source.ntop"),
                ],
                work,
                request.timeout_s,
                "ntop",
                solver_name="nTop Automate",
                cancel_event=cancel_event,
            )
            target = work / name
            if (
                target.is_symlink()
                or not target.is_file()
                or not 0 < target.stat().st_size <= 64 * 1024**2
            ):
                raise SolveError(
                    "nTop did not produce the configured regular export file within 64 MiB."
                )
            metrics = work / "ntop-results.json"
            if (
                metrics.is_symlink()
                or not metrics.is_file()
                or metrics.stat().st_size > 1024**2
            ):
                raise SolveError(
                    "Missing or oversized nTop output JSON; inspect runtime logs."
                )
            json.loads(metrics.read_text(encoding="utf-8-sig"))
            if _hash(work / "source.ntop") != before or _hash(source) != before:
                raise SolveError(
                    "nTop notebook changed during export; conversion rejected."
                )
            if _hash(executable) != report["executable_sha256"]:
                raise SolveError("nTop executable changed during export.")
        report.update(
            passed=True, source_unchanged=True, export_sha256=_hash(folder / name)
        )
        return folder
    except Exception as exc:
        report["error"] = str(exc)
        raise NativeCheckError("nTop export failed: " + str(exc), folder) from exc
    finally:
        seal_run(folder, report)
