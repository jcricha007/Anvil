"""Short native execution paths with bounded, preserved archive diagnostics."""

import os, shutil, tempfile
from time import sleep
from contextlib import contextmanager
from pathlib import Path
from .models import CaseError, SolveError


def _retry_locked_removal(operation, path, error):
    """Retry only the failed unlink or rmdir after a short Windows sharing conflict."""
    if operation not in (os.unlink, os.remove, os.rmdir) or getattr(error, "winerror", None) not in (32, 33):
        raise error
    for delay in (.05, .15, .4):
        sleep(delay)
        try:
            return operation(path)
        except FileNotFoundError:
            return
        except OSError as exc:
            if getattr(exc, "winerror", None) not in (32, 33) or delay == .4:
                raise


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
    job_error = None
    try:
        yield work
    except BaseException as exc:
        job_error = exc
        raise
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
            try:
                shutil.rmtree(work, onexc=_retry_locked_removal)
            except OSError as exc:
                report["retained_native_work_directory"] = str(work)
                if job_error is None:
                    raise
                # The archive is complete. Preserve the solver's original failure.
                job_error.add_note(f"Native cleanup incomplete at {work}: {exc}")
