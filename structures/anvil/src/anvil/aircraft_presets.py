"""Application-owned Vulcan geometry; no mesher or sibling app needed at startup."""
import gzip
import hashlib
import json
from importlib.resources import files
from pathlib import Path


def vulcan_preview():
    return json.loads(files('anvil').joinpath('data/vulcan-preview.json').read_text(encoding='utf-8'))


def is_vulcan(path):
    preview = vulcan_preview()
    try:
        source = Path(path)
        return (source.is_file() and source.stat().st_size == preview['step_bytes']
                and hashlib.sha256(source.read_bytes()).hexdigest() == preview['step_sha256'])
    except OSError:
        return False


def write_vulcan(directory):
    """Unpack the pinned CAD into the caller's owned working directory."""
    preview = vulcan_preview()
    data = gzip.decompress(files('anvil').joinpath('data/vulcan-cad.step.gz').read_bytes())
    if (len(data) != preview['step_bytes']
            or hashlib.sha256(data).hexdigest() != preview['step_sha256']):
        raise ValueError('Bundled Vulcan CAD does not match its preview identity.')
    target = Path(directory) / 'Vulcan-Rev-001.step'
    target.write_bytes(data)
    return target
