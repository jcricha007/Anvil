"""Optional coupling runtime/configuration/protocol commands; no eager binding import."""

import json
from pathlib import Path
from .coupling import (
    CouplingReference,
    probe_coupling_runtime,
    run_coupling_reference,
    read_coupling_run,
    coupling_configuration,
)
from .engineering_runs import new_run, seal_run
from .io import read_utf8_text, case_digest


def configure(subs):
    for name in ["check-coupling-runtime", "acceptance-coupling"]:
        p = subs.add_parser(name)
        p.add_argument("--python", type=Path)
        p.add_argument("--output", type=Path, default=Path("runs"))
        if name == "acceptance-coupling":
            p.add_argument("--request", type=Path)
            p.add_argument("--timeout", type=float, default=60)
    p = subs.add_parser("export-coupling-reference")
    p.add_argument("--request", type=Path)
    p.add_argument("--output", type=Path, default=Path("runs"))
    p = subs.add_parser("inspect-coupling-run")
    p.add_argument("run", type=Path)


def dispatch(a):
    if a.command == "check-coupling-runtime":
        result = probe_coupling_runtime(a.output, python=a.python)
        print(json.dumps(result, indent=2))
        return 0 if result.get("socket_transport_ready") else 1
    if a.command == "acceptance-coupling":
        request = CouplingReference.model_validate_json(read_utf8_text(a.request)) if a.request else CouplingReference()
        folder, report = run_coupling_reference(
            request=request, output=a.output, python=a.python, timeout_s=a.timeout
        )
        print(
            json.dumps(
                {
                    "directory": str(folder),
                    **{k: v for k, v in report.items() if k not in {"files"}},
                },
                indent=2,
            )
        )
        return 0 if report["passed"] else 1
    if a.command == "export-coupling-reference":
        c = (
            CouplingReference.model_validate_json(read_utf8_text(a.request))
            if a.request
            else CouplingReference()
        )
        folder = new_run(c, a.output, "precice-input")
        (folder / "precice-config.xml").write_text(
            coupling_configuration(c), encoding="utf-8"
        )
        seal_run(
            folder,
            {
                "kind": "precice_input",
                "status": "export_only",
                "native_participants_executed": False,
                "request_sha256": case_digest(c),
            },
        )
        print(json.dumps({"directory": str(folder), "status": "export_only"}, indent=2))
        return 0
    if a.command == "inspect-coupling-run":
        loaded = read_coupling_run(a.run)
        print(
            json.dumps(
                {"directory": str(loaded["directory"]), "result": loaded["result"]},
                indent=2,
            )
        )
        return 0
    return None
