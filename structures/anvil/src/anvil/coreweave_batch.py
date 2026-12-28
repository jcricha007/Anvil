"""Rerun a frozen panel study into a separate folder without changing the source."""
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from oxcart_coreweave.analysis_study import Study, digest, encode
from oxcart_coreweave.workspace_cases import selected, differences
from .coreweave_analysis import save, receipt


def pairing(current, baseline, *, by_name=False):
    """Return current to baseline IDs. Independent imports require explicit pairing."""
    def cases(index):
        study = Study(index)
        result = {}
        for key, case in study.data["cases"].items():
            revision = study.data["revisions"][case["selected"]]
            label = revision["source_case"]
            if label in result:
                raise ValueError("Repeated source case.")
            result[label] = key
        return result

    left, right = cases(current), cases(baseline)
    if left.keys() != right.keys() or (left != right and not by_name):
        raise ValueError("Confirm pairing by exact source case for independent studies.")
    if any(left[k] != right[k] and left[k] in right.values() for k in left):
        raise ValueError("Conflicting persistent case IDs.")
    differences(selected(current)[0], selected(baseline)[0])
    return {left[name]: right[name] for name in left}


def rerun(index, raw, output, *, expected=None, checkpoint=lambda i,n: None):
    source = Study(Path(index).resolve(strict=True))
    stamp = sha256(source.original).hexdigest()
    if expected is not None and stamp != expected:
        raise ValueError("Study changed before launch.")
    root = Path(output).resolve()
    if root.is_relative_to(source.root):
        raise ValueError("Keep revision output outside the source study.")
    baseline, cases, _ = selected(source.path)
    frozen = {key:case["selected"] for key,case in source.data["cases"].items()}
    identity = dict(study=stamp, selected=frozen, design=sha256(raw).hexdigest())
    ticket = root/"inputs.json"
    if root.exists():
        if ticket.is_symlink() or not ticket.is_file() or ticket.read_bytes() != encode(identity):
            raise ValueError("Choose a new folder or retry exactly the same inputs.")
    else:
        root.mkdir(parents=True)
        with ticket.open("xb") as f:
            f.write(encode(identity))
    path = root/"revision.cwstudy"
    if path.exists():
        raise ValueError("Completed revision already exists.")
    draft = Study(root/(uuid4().hex+".pending"))
    for i,(key,revision) in enumerate(frozen.items(),1):
        checkpoint(i,len(frozen))
        name = source.data["revisions"][revision]["source_case"]
        request = cases[name].request
        # New directories on retry also preserve any interrupted files for inspection.
        folder = root/("run-"+uuid4().hex)
        save(raw, request, folder)
        record = receipt(folder)
        draft.data["cases"][key] = dict(source.data["cases"][key], selected=None)
        draft.add(folder, record, name, key)
    draft.data["parent"] = identity
    draft.save()
    fresh = selected(source.path)[0]
    if source.path.read_bytes() != source.original or digest(fresh.report) != digest(baseline.report):
        raise ValueError("Source selection changed during solve.")
    current = selected(draft.path)[0]
    differences(current, fresh)
    checkpoint(len(frozen), len(frozen))
    # Publish only a complete, replayed index, never a partial active study.
    publish_index(draft.path, path)
    return path


def publish_index(pending, path):
    """Publish a new index without overwriting a concurrent writer."""
    import os
    if os.name == "nt":
        os.rename(pending, path)
    else:
        os.link(pending, path)
        pending.unlink()


def main():
    import argparse
    import json
    parser = argparse.ArgumentParser()
    for arg in ("index", "project", "output", "progress"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("expected")
    args = parser.parse_args()
    def update(i,n):
        args.progress.write_text(f"Checking case {i} of {n}", encoding="utf8")
    path = rerun(args.index, args.project.read_bytes(), args.output,
                 expected=args.expected, checkpoint=update)
    print(json.dumps(str(path)))


if __name__ == "__main__":
    main()
