"""Short native execution paths with bounded, preserved archive diagnostics."""

import os, shutil, tempfile
from contextlib import contextmanager
from pathlib import Path
from .models import CaseError, SolveError


@contextmanager
def native_workspace(
    archive,
    report,
    *,
    short_path=None,
    root_env="ANVIL_CALCULIX_WORK_ROOT",
    directory_name="anvil-ccx",
    recursive=False,
):
    """Keep Windows native file operations out of deeply nested study archives.

    Python can archive long paths that legacy native solver I/O cannot open.
    Every run gets a private execution directory; bounded files are preserved in
    the requested archive on success and failure before the workspace is removed.
    """
    archive = Path(archive)
    if short_path is None:
        short_path = os.name == "nt"
    if not short_path:
        yield archive
        return
    selected = os.environ.get(root_env)
    root = Path(selected) if selected else Path(tempfile.gettempdir()) / directory_name
    root = root.expanduser().resolve()
    if len(str(root)) > 150:
        raise CaseError(
            f"Select a shorter native workspace with {root_env} (at most 150 characters)."
        )
    root.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="job-", dir=root))
    report["native_work_directory"] = str(work)
    report["native_work_policy"] = "isolated_short_path"
    try:
        yield work
    finally:
        # Only this job's regular, bounded native files are copied. Never clean
        # an external directory or erase the last diagnostics after a copy error.
        from .mystran_native import MAX_FILE_BYTES, MAX_WORK_BYTES

        copied = 0
        skipped = []
        try:
            items = work.rglob("*") if recursive else work.iterdir()
            for item in sorted(items, key=lambda p: (not p.name.endswith(".log"), str(p))):
                if recursive and item.is_dir() and not item.is_symlink():
                    continue
                if (
                    item.is_symlink()
                    or not item.is_file()
                    or item.stat().st_size > MAX_FILE_BYTES
                ):
                    skipped.append(item.name)
                    continue
                copied += item.stat().st_size
                if copied > MAX_WORK_BYTES:
                    skipped.append(item.name)
                    continue
                target = archive / item.relative_to(work)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(item, target)
            report["native_work_skipped_artifacts"] = skipped
            if skipped:
                report["retained_native_work_directory"] = str(work)
                raise SolveError(
                    "Native workspace contains unsupported/oversized artifacts; execution directory retained."
                )
        except Exception:
            report["retained_native_work_directory"] = str(work)
            raise
        else:
            shutil.rmtree(work)
