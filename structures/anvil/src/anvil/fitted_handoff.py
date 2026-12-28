"""Bounded transport for an installed assembly paired with the active CAD file."""
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import re
from zipfile import BadZipFile, ZipFile, ZIP_DEFLATED, ZIP_STORED

from .beam_archives import _bytes
from .fitted_case import read_kit

_REQUIRED = {"structure.json", "load-path.json", "connections.csv", "fasteners.csv", "bores.csv"}
_MIB = 1024**2


def _unpack(raw, folder):
    with ZipFile(BytesIO(raw)) as archive:
        seen = set()
        entries = archive.infolist()
        if len(entries) > 256+len(_REQUIRED) or sum(i.file_size for i in entries) > 300*_MIB:
            raise ValueError("Oversized structural handoff.")
        for item in entries:
            name = item.filename
            if (item.orig_filename != name or name.casefold() in seen or item.file_size > 64*_MIB
                    or item.compress_type not in (ZIP_DEFLATED, ZIP_STORED) or item.flag_bits & 1
                    or (name not in _REQUIRED and name != "preview.npz" and not re.fullmatch(r"part-[A-Za-z][A-Za-z0-9_.-]{0,95}\.step", name))):
                raise ValueError("Unexpected structural handoff entry.")
            seen.add(name.casefold())
            # Only write regular files with approved flat names, regardless of ZIP attributes.
            with archive.open(item) as src, (folder/name).open("xb") as out:
                while chunk := src.read(_MIB):
                    out.write(chunk)
        if not _REQUIRED <= seen:
            raise ValueError("Incomplete structural handoff.")


@dataclass(frozen=True)
class Link:
    step: Path
    cad: str
    companion: str | None

    def check(self, current):
        if not current or Path(current).absolute() != self.step or self != fingerprint(self.step):
            raise ValueError("HELIX geometry changed. Reopen the installed assembly before continuing.")


def fingerprint(step, raw=None, archive=None):
    companion = Path(str(step)+".anvil.zip")
    if raw is None:
        raw = _bytes(step, 64*_MIB)
    if archive is None and companion.exists():
        archive = _bytes(companion, 96*_MIB)
    return Link(step, sha256(raw).hexdigest(), sha256(archive).hexdigest() if archive is not None else None)


def inherit(current, scratch):
    if not current:
        return None
    step = Path(current).absolute()
    companion = Path(str(step)+".anvil.zip")
    if companion.exists():
        cad, archive = _bytes(step, 64*_MIB), _bytes(companion, 96*_MIB)
        link = fingerprint(step, cad, archive)
        root = Path(scratch)/"HELIX"
        root.mkdir()
        (root/"structure.step").write_bytes(cad)
        try:
            _unpack(archive, root)
        except BadZipFile as exc:
            raise ValueError("Corrupt HELIX companion. Share the assembly again.") from exc
        kit = read_kit(root)
        if len(list(root.iterdir())) != len(kit["parts"])+len(_REQUIRED)+1+bool(kit["surface_sha256"]):
            raise ValueError("Unexpected members in the HELIX companion.")
        return root, link
    if step.name == "structure.step" and (step.parent/"load-path.json").is_file():
        return step.parent, fingerprint(step)
    return None
