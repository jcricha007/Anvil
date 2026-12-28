"""Optional Windows SolidWorks-to-STEP bridge; source models are opened read-only."""

import ctypes, json, os, sys
from pathlib import Path
from .models import CaseError, SolveError


def _process_identity(pid, *, terminate=False, expected=None):
    """Identify a process by PID, image and creation time before owned cleanup."""
    from ctypes import wintypes as w

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
    kernel.OpenProcess.restype = w.HANDLE
    kernel.CloseHandle.argtypes = [w.HANDLE]
    kernel.GetProcessTimes.argtypes = [
        w.HANDLE,
        ctypes.POINTER(w.FILETIME),
        ctypes.POINTER(w.FILETIME),
        ctypes.POINTER(w.FILETIME),
        ctypes.POINTER(w.FILETIME),
    ]
    kernel.QueryFullProcessImageNameW.argtypes = [
        w.HANDLE,
        w.DWORD,
        w.LPWSTR,
        ctypes.POINTER(w.DWORD),
    ]
    kernel.TerminateProcess.argtypes = [w.HANDLE, w.UINT]
    handle = kernel.OpenProcess(0x1000 | (1 if terminate else 0), False, pid)
    if not handle:
        return None
    try:
        times = [w.FILETIME() for _ in range(4)]
        size = w.DWORD(32768)
        image = ctypes.create_unicode_buffer(size.value)
        if not kernel.GetProcessTimes(
            handle, *[ctypes.byref(t) for t in times]
        ) or not kernel.QueryFullProcessImageNameW(
            handle, 0, image, ctypes.byref(size)
        ):
            return None
        identity = {
            "pid": int(pid),
            "image": image.value,
            "created": (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime,
        }
        if terminate:
            if (
                identity != expected
                or Path(identity["image"]).name.lower() != "sldworks.exe"
            ):
                raise SolveError(
                    "SolidWorks cleanup identity mismatch; process was not terminated."
                )
            if not kernel.TerminateProcess(handle, 1):
                raise SolveError("Could not stop the owned SolidWorks export instance.")
        return identity
    finally:
        kernel.CloseHandle(handle)


def _pids():
    import csv, subprocess, io

    result = subprocess.run(
        ["tasklist", "/FI", "IMAGENAME eq SLDWORKS.exe", "/FO", "CSV", "/NH"],
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
    )
    return {
        int(row[1])
        for row in csv.reader(io.StringIO(result.stdout))
        if len(row) > 1 and row[0].lower() == "sldworks.exe"
    }


def cleanup_owned_export(work):
    record = work / "solidworks-process.json"
    if os.name != "nt" or not record.is_file():
        return
    identity = json.loads(record.read_text(encoding="utf-8"))
    _process_identity(identity["pid"], terminate=True, expected=identity)


def convert_solidworks(source, output="runs", *, timeout_s=120, cancel_event=None):
    from .engineering_runs import new_run, seal_run
    from .native_workspace import native_workspace
    from .mystran_native import _execute, _hash, NativeCheckError
    from .interchange import InterchangeRequest

    if os.name != "nt":
        raise CaseError(
            "Native SolidWorks part import requires Windows and installed licensed SolidWorks; export STEP on other platforms."
        )
    from importlib.metadata import version, PackageNotFoundError

    try:
        if version("pywin32") != "311":
            raise CaseError(
                "The experimental bridge requires pywin32==311; install .[solidworks]."
            )
    except PackageNotFoundError as exc:
        raise CaseError(
            "Install ANVIL with .[solidworks] for native SolidWorks part conversion."
        ) from exc
    source = Path(source).expanduser()
    if (
        source.is_symlink()
        or not source.is_file()
        or source.suffix.lower() not in {".sldprt", ".sldasm"}
        or source.stat().st_size > 256 * 1024**2
    ):
        raise CaseError(
            "Choose a regular .sldprt or .sldasm file up to 256 MiB. Native assembly export is experimental."
        )
    source = source.resolve()
    before = _hash(source)
    request = InterchangeRequest(
        mode="solidworks", source=str(source), units="mm", timeout_s=timeout_s
    )
    folder = new_run(request, output, "solidworks-export")
    report = {
        "kind": "solidworks_export",
        "passed": False,
        "source_sha256": before,
        "qualification": "experimental_windows_acceptance_required",
        "source_kind": "assembly" if source.suffix.lower() == ".sldasm" else "part",
    }
    try:
        with native_workspace(
            folder, report, root_env="ANVIL_CAD_WORK_ROOT", directory_name="anvil-cad"
        ) as work:
            if work != folder:
                (work / "request.json").write_bytes(
                    (folder / "request.json").read_bytes()
                )
            try:
                _execute(
                    [sys.executable, "-m", "anvil.solidworks_bridge", str(work)],
                    work,
                    timeout_s,
                    "export",
                    solver_name="SolidWorks",
                    cancel_event=cancel_event,
                )
            finally:
                cleanup_owned_export(work)
        if _hash(source) != before:
            raise SolveError(
                "Source SolidWorks file changed during conversion; export rejected."
            )
        target = folder / "converted.step"
        if (
            target.is_symlink()
            or not target.is_file()
            or not 0 < target.stat().st_size <= 64 * 1024**2
        ):
            raise SolveError("SolidWorks did not produce STEP geometry.")
        if any(
            p != target and p.suffix.lower() in {".step", ".stp"}
            for p in folder.iterdir()
        ):
            raise SolveError(
                "SolidWorks produced split STEP files. Export a single self-contained STEP assembly manually."
            )
        step_text = target.read_text(encoding="latin-1").upper()
        if "EXTERNALLY_DEFINED_REPRESENTATION" in step_text:
            raise SolveError(
                "Externally referenced STEP representations are unsupported. Export a single self-contained STEP manually."
            )
        report.update(passed=True, source_unchanged=True, step_sha256=_hash(target))
        return folder
    except Exception as exc:
        report["error"] = str(exc)
        raise NativeCheckError("SolidWorks export failed: " + str(exc), folder) from exc
    finally:
        seal_run(folder, report)


def _export(work):
    import pythoncom
    from win32com.client import DispatchEx, VARIANT

    request = json.loads((work / "request.json").read_text(encoding="utf-8"))
    source = Path(request["source"])
    before = _pids()
    app = doc = None
    owned = False
    pythoncom.CoInitialize()
    try:
        app = DispatchEx("SldWorks.Application")
        pid = int(app.GetProcessID())
        if pid in before:
            raise SolveError(
                "SolidWorks did not provide a dedicated instance; existing sessions were left untouched."
            )
        identity = _process_identity(pid)
        if identity is None or Path(identity["image"]).name.lower() != "sldworks.exe":
            raise SolveError("Could not identify the dedicated SolidWorks process.")
        owned = True
        (work / "solidworks-process.json").write_text(
            json.dumps(identity), encoding="utf-8"
        )
        app.Visible = False

        def number():
            return VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)

        error, warning = number(), number()
        document_type = 2 if source.suffix.lower() == ".sldasm" else 1
        doc = app.OpenDoc6(
            str(source), document_type, 3, "", error, warning
        )  # part/assembly, silent | read-only
        if doc is None or error.value or (document_type == 2 and warning.value):
            raise SolveError(
                f"SolidWorks OpenDoc6 error={error.value}, warning={warning.value}."
            )
        active_error = number()
        active = app.ActivateDoc3(doc.GetTitle(), False, 0, active_error)
        if active is None or active_error.value:
            raise SolveError(
                "SolidWorks could not activate the read-only part for export."
            )
        doc = active
        if Path(doc.GetPathName()).resolve() != source.resolve():
            raise SolveError(
                "Active SolidWorks model does not match the selected source."
            )
        doc.ClearSelection2(True)
        error, warning = number(), number()
        ok = doc.Extension.SaveAs3(
            str(work / "converted.step"), 0, 1, None, None, error, warning
        )
        if not ok or error.value:
            raise SolveError(
                f"SolidWorks STEP export error={error.value}, warning={warning.value}."
            )
        (work / "solidworks-export.json").write_text(
            json.dumps(
                {
                    "revision": str(app.RevisionNumber()),
                    "save_warning": warning.value,
                    "source_opened_read_only": True,
                    "dedicated_instance": True,
                    "document_type": document_type,
                    "assembly_policy": "current resolved configuration; select one STEP body for analysis",
                    "step_units": "embedded STEP units",
                },
                indent=2,
            ),
            encoding="utf-8",
        )
    finally:
        if owned and app is not None:
            try:
                if doc is not None:
                    app.CloseDoc(doc.GetTitle())
                app.ExitApp()
            finally:
                doc = app = None
        pythoncom.CoUninitialize()


if __name__ == "__main__":
    _export(Path(sys.argv[1]))
