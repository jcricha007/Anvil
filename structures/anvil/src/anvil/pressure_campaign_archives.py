"""Bounded, relocation-stable snapshots of verified one-way pressure evidence."""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import stat

from .cfd_transfer import _digest, read_one_way_run

MAX_FILE_BYTES = 512 * 1024**2
MAX_TOTAL_BYTES = 128 * 1024**3
MAX_RUN_FILES = 512
MAX_CAMPAIGN_FILES = 16 * MAX_RUN_FILES


def _no_link_path(path):
    # Strength archives also use inventory in standalone Anvil installations.
    for part in (path, *path.parents):
        info = part.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
            raise ValueError('Capture paths cannot contain links or reparse points.')


def safe_relative(name):
    if not isinstance(name, str) or not name or len(name) > 1024:
        raise ValueError('Invalid pressure archive member path.')
    path = PurePosixPath(name)
    reserved = {'CON', 'PRN', 'AUX', 'NUL', *('COM'+str(i) for i in range(1, 10)),
                *('LPT'+str(i) for i in range(1, 10))}
    if (path.is_absolute() or path.as_posix() != name or '\\' in name or ':' in name
            or any(part in {'.', '..'} or part.rstrip(' .') != part or
                   part.split('.')[0].upper() in reserved for part in path.parts)):
        raise ValueError('Unsafe pressure archive member path.')
    return path


def bounded_json(path, limit=2*1024**2):
    from whisper.captured_project_setup import _read
    return json.loads(_read(Path(path), limit))


def evidence_digest(loaded):
    """No display label or filesystem location participates in evidence identity."""
    return _digest(dict(transfer=loaded['transfer'], native_report=loaded['report']))


def _member(source, *, destination=None, checkpoint=lambda: None):
    source = Path(source)
    _no_link_path(source)
    initial = source.lstat()
    if not stat.S_ISREG(initial.st_mode) or initial.st_size > MAX_FILE_BYTES:
        raise ValueError('Pressure archive member exceeds the regular-file budget.')
    fd = os.open(source, os.O_RDONLY | getattr(os, 'O_BINARY', 0)
                 | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0))
    target = None
    try:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode) or before.st_size > MAX_FILE_BYTES:
            raise ValueError('Pressure archive member exceeds the regular-file budget.')
        if destination is not None:
            destination = Path(destination)
            destination.parent.mkdir(parents=True, exist_ok=True)
            target = destination.open('xb')
        digest, total = hashlib.sha256(), 0
        with os.fdopen(fd, 'rb', closefd=False) as stream:
            while chunk := stream.read(1024**2):
                checkpoint()
                total += len(chunk)
                if total > before.st_size:
                    raise ValueError('Pressure archive member changed while reading.')
                digest.update(chunk)
                if target is not None: target.write(chunk)
        after = os.fstat(fd)
        identity = lambda s: (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns)
        if total != before.st_size or identity(before) != identity(after):
            raise ValueError('Pressure archive member changed while reading.')
        checkpoint()
        return dict(sha256=digest.hexdigest(), bytes=total)
    finally:
        if target is not None: target.close()
        os.close(fd)


def inventory(root, *, max_files=MAX_CAMPAIGN_FILES, checkpoint=lambda: None):
    """Reject unsafe entries before replay; include all regular file identities."""
    root = Path(root)
    _no_link_path(root)
    if not root.is_dir(): raise ValueError('Select a regular campaign directory.')
    entries, total, files, folded = 0, 0, {}, set()
    for path in root.rglob('*'):
        checkpoint(); entries += 1
        if entries > max_files*2:
            raise ValueError('Pressure archive entry budget exceeded.')
        _no_link_path(path)
        name = path.relative_to(root).as_posix()
        safe_relative(name)
        if name.casefold() in folded:
            raise ValueError('Pressure archive paths collide on case-insensitive filesystems.')
        folded.add(name.casefold())
        info = path.stat()
        if stat.S_ISDIR(info.st_mode): continue
        if not stat.S_ISREG(info.st_mode): raise ValueError('Non-regular pressure archive member.')
        total += info.st_size
        if len(files) >= max_files or total > MAX_TOTAL_BYTES:
            raise ValueError('Pressure archive file/byte budget exceeded.')
        files[name] = _member(path, checkpoint=checkpoint)
    return files


def _source_names(root, checkpoint):
    _no_link_path(root)
    report = bounded_json(root/'solid/run.json', 128*1024)
    recorded = report.get('files')
    if not isinstance(recorded, dict) or len(recorded) > MAX_RUN_FILES:
        raise ValueError('Invalid native pressure-case file inventory.')
    names = {'pressure.json', 'transfer.json', 'unloaded-case.json', 'solid/run.json', 'cfd/pressure.json'}
    if (root/'coupling-run.json').exists(): names.add('coupling-run.json')
    for name in recorded:
        names.add('solid/'+str(safe_relative(name)))
    entries = 0
    for path in (root/'cfd/source').rglob('*'):
        checkpoint(); entries += 1
        if entries > 512: raise ValueError('Captured CFD source entry budget exceeded.')
        _no_link_path(path)
        if path.is_file(): names.add(path.relative_to(root).as_posix())
        elif not path.is_dir(): raise ValueError('Non-regular CFD source member.')
    if len(names) > MAX_RUN_FILES or len({n.casefold() for n in names}) != len(names):
        raise ValueError('Pressure source file inventory exceeds its budget or has colliding paths.')
    for name in names: safe_relative(name)
    return sorted(names)


def snapshot_pressure_run(directory, output, *, expected_evidence_sha256=None, checkpoint=lambda: None):
    """Copy required evidence, replay the copy and match its stable source pin.

    The destination must be new and outside the source. A failed capture may
    leave a partial destination; callers publish a completion manifest only
    after this function succeeds. No executable is launched during capture.
    """
    source, output = Path(directory).absolute(), Path(output).absolute()
    checkpoint(); _no_link_path(source)
    if output.exists() or output.resolve().is_relative_to(source.resolve()):
        raise ValueError('Choose a new snapshot directory outside the original pressure run.')
    if expected_evidence_sha256 is None:
        loaded = read_one_way_run(source, checkpoint=checkpoint)
        expected_evidence_sha256 = evidence_digest(loaded)
        del loaded
    names = _source_names(source, checkpoint)
    output.parent.mkdir(parents=True, exist_ok=True)
    _no_link_path(output.parent)
    output.mkdir()
    files, total = {}, 0
    for name in names:
        checkpoint()
        files[name] = _member(source/name, destination=output/name, checkpoint=checkpoint)
        total += files[name]['bytes']
        if total > MAX_TOTAL_BYTES: raise ValueError('Pressure snapshot byte budget exceeded.')
    loaded = read_one_way_run(output, checkpoint=checkpoint)
    digest = evidence_digest(loaded)
    if digest != expected_evidence_sha256:
        raise ValueError('Pressure evidence changed during capture.')
    checkpoint()
    return dict(directory=output, evidence_sha256=digest, files=files)
