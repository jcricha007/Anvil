"""Transport an installed study in a closed VALINOR project copy."""
import argparse
from hashlib import file_digest
import json
import os
from pathlib import Path, PureWindowsPath
import shutil
from tempfile import TemporaryDirectory
from uuid import UUID, uuid4

from .beam_archives import _bytes
from .fitted_case import digest, read_kit
from .fitted_study import study
from .valinor import _call, _path, publish_new, transfer

FORMAT = "anvil-installed/1"
REQUIRED = ("preview.json", "nodes.npy", "cells.npy", "solution/report.json",
            "solution/displacement.npy", "solution/von-mises.npy")


def _hash(path):
    with path.open("rb") as source:
        return file_digest(source, "sha256").hexdigest()


def _check(path):
    if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
        raise ValueError(f"Linked study entry {path.name}.")


def _relative(name):
    path = PureWindowsPath(name)
    if (not path.parts or path.anchor or path.as_posix() != name or
            any(part == ".." or part.endswith((" ", ".")) or PureWindowsPath(part).is_reserved()
                or any(c in '<>:"|?*' or ord(c) < 32 for c in part) for part in path.parts)):
        raise ValueError("Unsafe installed attachment name.")
    if (name not in REQUIRED and name not in {"selected.json", "reference.json"} and
            not (len(path.parts) == 2 and path.parts[0] == "kit") and
            not (len(path.parts) >= 2 and path.parts[0] == "pressure")):
        raise ValueError("Unexpected installed attachment.")
    return Path(*path.parts)


def _selection(root):
    view = study(root)
    if "report" not in view:
        raise ValueError("Solve the study before saving.")
    data = view["preview"]["data"]
    report = digest(json.loads(_bytes(root/"solution/report.json", 32*1024**2)))
    selected = None
    if (root/"selected.json").exists():
        selected = json.loads(_bytes(root/"selected.json", 32*1024**2))
        r = selected["data"]
        if (digest(r) != selected["sha256"] or r["format"] != "anvil-installed-review-v1"
                or r["pin"] != view["preview"]["sha256"] or r["report"] != report):
            raise ValueError("Selected review belongs to another solution.")
    if (root/"reference.json").exists():
        from .wing_reference import replay
        replay(root)
    identity = dict(preview=view["preview"]["sha256"], report=report,
                    setup=digest(data["setup"]), materials=digest(data["audit"]["cards"]),
                    loads=digest(data["audit"]["sources"]), mesh=digest([data["nodes"], data["cells"]]),
                    selected=selected["sha256"] if selected else None)
    return identity, selected


def _copy(source, destination):
    _check(source)
    if not source.is_file():
        raise ValueError(f"Expected regular attachment {source.name}.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with source.open("rb") as src, destination.open("xb") as dst:
        shutil.copyfileobj(src, dst, 1024*1024)


def _snapshot(source, root, selected):
    _check(source)
    for name in ("kit", "solution", "pressure"):
        _check(source/name)
    (root/"kit").mkdir(parents=True)
    read_kit(source/"kit", root/"kit")
    for name in REQUIRED:
        _copy(source/name, root/name)
    if (source/"reference.json").exists():
        _copy(source/"reference.json", root/"reference.json")
    if selected is not None:
        (root/"selected.json").write_bytes(json.dumps(selected, allow_nan=False).encode())
    if json.loads(_bytes(root/"preview.json", 32*1024**2))["data"]["setup"].get("flight"):
        for directory, children, files in os.walk(source/"pressure", onerror=_fail):
            for name in children:
                _check(Path(directory)/name)
            for name in files:
                path = Path(directory)/name
                _copy(path, root/_relative(path.relative_to(source).as_posix()))


def _fail(err):
    raise err


def save(directory, output, *, project=None, expected=None, document=None, selected=None, pin=None, report=None):
    source = Path(directory).absolute()
    target = _path(output, ".valinor", new=True)
    if target.resolve().is_relative_to(source.resolve()):
        raise ValueError("Save the project outside the study.")
    original = _path(project, ".valinor") if project else None
    if bool(project) != bool(expected) or (document and not project):
        raise ValueError("Supply a snapshot for an existing project.")
    with TemporaryDirectory(dir=target.parent, prefix=".anvil-") as temp:
        stage = Path(temp)
        root = stage/"study"
        _snapshot(source, root, selected)
        identity, _ = _selection(root)
        if (pin and pin != identity["preview"]) or (report and report != identity["report"]):
            raise ValueError("Reviewed study changed before save.")
        files = []
        for path in sorted(p for p in root.rglob("*") if p.is_file()):
            key = uuid4()
            name = path.relative_to(root).as_posix()
            _relative(name)
            files.append(dict(id=str(key), name=name, sha256=_hash(path), size=path.stat().st_size))
            path.rename(stage/key.hex)
        model = stage/"manifest.json"
        model.write_bytes(json.dumps(dict(format=FORMAT, identity=identity, files=files), allow_nan=False).encode())
        result = _call(dict(Action="save-study", Model=str(model), ModelDigest=_hash(model),
                            Expected=expected, Document=str(UUID(str(document))) if document else None,
                            Project=str(original) if original else None, Revision=None, Output=str(stage/"new.valinor")))
        if _hash(stage/"new.valinor") != result["snapshot"] or _hash(model) != result["sha256"]:
            raise ValueError("Staged project or study changed.")
        publish_new(stage/"new.valinor", target)
        return result


def restore(project, output, document, expected, *, revision=None):
    project = _path(project, ".valinor")
    target = Path(output).absolute()
    if target.exists() or target.is_symlink():
        raise FileExistsError("Choose a new extraction directory.")
    with TemporaryDirectory(dir=target.parent, prefix=".anvil-") as temp:
        stage = Path(temp)
        result = _call(dict(Action="open-study", Project=str(project), Expected=expected,
                            Document=str(UUID(str(document))), Revision=str(UUID(str(revision))) if revision else None,
                            Output=str(stage), Model=None, ModelDigest=None))
        path = stage/"manifest.json"
        if _hash(path) != result["sha256"]:
            raise ValueError("Extracted manifest changed.")
        manifest = json.loads(_bytes(path, 16*1024**2))
        root = stage/"study"
        seen = set()
        for row in manifest["files"]:
            src = stage/UUID(row["id"]).hex
            dest = root/_relative(row["name"])
            if (row["name"].casefold() in seen or not src.is_file() or src.stat().st_size != row["size"]
                    or _hash(src) != row["sha256"]):
                raise ValueError(f"Missing, repeated or changed attachment {row['name']}.")
            seen.add(row["name"].casefold())
            dest.parent.mkdir(parents=True, exist_ok=True)
            src.rename(dest)
        identity, selected = _selection(root)
        if manifest["format"] != FORMAT or identity != manifest["identity"]:
            raise ValueError("Installed study failed replay.")
        root.rename(target)
        return dict(directory=str(target), pin=identity["preview"], report=identity["report"], selected=selected)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("list", "save", "open"))
    parser.add_argument("path")
    parser.add_argument("--project")
    parser.add_argument("--output")
    parser.add_argument("--document")
    parser.add_argument("--expected")
    parser.add_argument("--revision")
    parser.add_argument("--selected", type=Path)
    args = parser.parse_args()
    if args.action == "list":
        result = transfer("list", project=args.path, revision=args.revision)
        result["documents"] = [d for d in result["documents"] if d["format"] == FORMAT and d["owner"] == "anvil.fea"]
    elif args.action == "save":
        result = save(args.path, args.output, project=args.project, expected=args.expected, document=args.document,
                      selected=json.loads(_bytes(args.selected, 32*1024**2)) if args.selected else None)
    else:
        result = restore(args.path, args.output, args.document, args.expected, revision=args.revision)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
