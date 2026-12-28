"""Copy saved native models into and out of closed VALINOR projects."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from uuid import UUID

from .valinor_models import describe, read_bytes


def bridge_path():
    # Never use the current directory, PATH or a path embedded in a document.
    configured = os.environ.get("ANVIL_VALINOR_BRIDGE")
    if configured:
        binary = Path(configured)
        if not binary.is_absolute():
            raise ValueError("ANVIL_VALINOR_BRIDGE must be an absolute path to AnvilBridge.exe.")
    else:
        root = Path(__file__).resolve().parents[4]
        binary = root / "integration/valinor/bin/Release/net10.0-windows/AnvilBridge.exe"
    if binary.name.lower() != "anvilbridge.exe" or not binary.is_file():
        raise FileNotFoundError("Build the optional ANVIL bridge. See integration/valinor/README.md.")
    return binary


def _call(job):
    binary = bridge_path()
    try:
        result = subprocess.run(
            [str(binary)], cwd=binary.parent, input=json.dumps(job).encode("utf-8"),
            capture_output=True, timeout=300,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError("VALINOR transfer timed out. The source was left unchanged.") from exc
    if result.returncode:
        raise ValueError(result.stderr.decode("utf-8", "replace").strip()[:1500]
                         or "The VALINOR bridge failed. Check the x64 .NET 10 runtime.")
    return json.loads(result.stdout)


def _path(value, suffix, *, new=False):
    path = Path(value).absolute()
    if path.suffix.lower() != suffix:
        raise ValueError(f"Choose a {suffix} file.")
    if new:
        if os.path.lexists(path):
            raise FileExistsError(f"Choose a new file. {path.name} already exists.")
        if not path.parent.is_dir():
            raise ValueError("Choose an existing output directory.")
        if suffix == ".valinor" and any(os.path.lexists(str(path) + s)
                                        for s in ("-wal", "-shm", "-journal")):
            raise ValueError("The destination has database sidecars. Choose a fresh project name.")
    elif not path.is_file():
        raise FileNotFoundError(f"Choose an existing {suffix} file.")
    return path


def publish_new(staged, destination):
    """Publish on the destination volume, without a check-then-overwrite window."""
    _path(destination, destination.suffix.lower(), new=True)
    if os.name == "nt":
        os.rename(staged, destination)  # Windows refuses an existing destination.
    else:
        os.link(staged, destination)


def transfer(action, *, project=None, model=None, output=None, document=None, revision=None, expected=None):
    if action not in {"create", "add", "revise", "list", "extract", "review"}:
        raise ValueError("Unknown project action.")
    if (project is None) != (action == "create") or (output is None) != (action in {"list", "review"}):
        raise ValueError("Unexpected project or destination.")
    if (model is not None) != (action in {"create", "add", "revise"}):
        raise ValueError("Choose a native model for create, add or revise.")
    if (document is not None) != (action in {"extract", "review", "revise"}):
        raise ValueError("Select a document by ID for extract, review or revise.")
    if revision is not None and action not in {"list", "extract", "review"}:
        raise ValueError("Earlier revisions are read-only.")
    if action not in {"create", "list"} and expected is None:
        raise ValueError("Inspect the project first and supply its snapshot.")
    if expected is not None and not re.fullmatch("[0-9a-f]{64}", expected):
        raise ValueError("Invalid project snapshot.")
    source = _path(project, ".valinor") if project is not None else None
    native = _path(model, ".json") if model is not None else None
    extracting = action in {"extract", "review"}
    suffix = ".json" if extracting else ".valinor"
    target = _path(output, suffix, new=True) if output is not None else None
    preview = describe(read_bytes(native)) if native else None
    job = {
        "Action": "extract" if extracting else action,
        "Project": str(source) if source else None,
        "Model": str(native) if native else None,
        "Output": None, "Expected": expected,
        "ModelDigest": preview["sha256"] if preview else None,
        "Document": str(UUID(str(document))) if document else None,
        "Revision": str(UUID(str(revision))) if revision else None,
    }
    if action == "list":
        return _call(job)

    with tempfile.TemporaryDirectory(prefix=".anvil-", dir=target.parent if target else None) as temp:
        stage = Path(temp) / ("verified" + suffix)
        job["Output"] = str(stage)
        result = _call(job)
        if extracting:
            preview = describe(read_bytes(stage))
        else:
            with stage.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != result["snapshot"]:
                    raise ValueError("The staged VALINOR project changed.")
        if result["sha256"] != preview["sha256"]:
            raise ValueError("The saved model does not match the selected document.")
        if action == "review":
            return preview
        publish_new(stage, target)
        return {**result, "output": str(target), "model": preview}


def main(argv):
    parser = argparse.ArgumentParser(prog="run_anvil.py --valinor",
                                     description="Exchange saved ANVIL models using new files.")
    commands = parser.add_subparsers(required=True, dest="action")
    commands.add_parser("preview", help="Validate and summarize a native model").add_argument("model")
    for action in ("create", "list", "add", "revise", "extract", "review"):
        command = commands.add_parser(action)
        if action != "create":
            command.add_argument("project")
            command.add_argument("--expected", required=action != "list", help="Snapshot from list")
        if action in {"create", "add", "revise"}:
            command.add_argument("model")
        if action not in {"list", "review"}:
            command.add_argument("output")
        if action in {"revise", "extract", "review"}:
            command.add_argument("--document", required=True)
        if action in {"list", "extract", "review"}:
            command.add_argument("--revision")
    args = vars(parser.parse_args(argv))
    try:
        data = (describe(read_bytes(_path(args["model"], ".json")))
                if args["action"] == "preview" else transfer(**args))
        print(json.dumps(data, indent=2, allow_nan=False))
        return 0
    except (OSError, ValueError, RuntimeError, ImportError) as exc:
        print(f"ANVIL project exchange failed: {exc}", file=sys.stderr)
        return 1
