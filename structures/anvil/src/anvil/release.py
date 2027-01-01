"""Fingerprint the shipped Python package, data, notices and launcher."""
from hashlib import sha256
from pathlib import Path
import argparse
import json

NAME = "anvil-build.json"


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def inventory(root):
    files = [root/"run_anvil.py", root/"LICENSE", root/"structures/anvil/THIRD_PARTY_NOTICES.md"]
    for folder in ("structures/anvil/src", "structures/anvil/docs"):
        files.extend(p for p in (root/folder).rglob("*") if p.is_file()
                     and "__pycache__" not in p.parts and p.suffix != ".pyc")
    return {p.relative_to(root).as_posix(): digest(p) for p in sorted(files)}


def manifest(root):
    import ast
    tree = ast.parse((root/"structures/anvil/src/anvil/__init__.py").read_bytes())
    version, = [ast.literal_eval(stmt.value) for stmt in tree.body if isinstance(stmt, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == "__version__" for t in stmt.targets)]
    items = inventory(root)
    key = sha256(json.dumps(items, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return dict(format="anvil-source/1", release=version, build_sha256=key, files=items)


def verify(root):
    actual = manifest(root)
    if json.loads((root/NAME).read_bytes()) != actual:
        raise ValueError("ANVIL package differs from the staged build.")
    return actual


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path)
    parser.add_argument("--seal", action="store_true")
    args = parser.parse_args()
    if args.seal:
        with (args.package/NAME).open("x", encoding="utf8") as f:
            json.dump(manifest(args.package), f, indent=2)
    result = verify(args.package)
    print(result["release"], result["build_sha256"])
