"""Recursive short native workspaces retain Elmer mesh/output evidence."""

from pathlib import Path
import sys
import json
import shutil
import pytest
from anvil.native_workspace import native_workspace
from anvil.models import SolveError, CaseError


def test_selected_windows_installation_environment_is_process_local(tmp_path,monkeypatch):
    import os
    from anvil.thermal_solid_native import elmer_environment
    monkeypatch.setenv("ELMER_HOME","old-install")
    before=dict(os.environ)
    binary=tmp_path/"Elmer 26.2/bin/ElmerSolver.exe"
    env=elmer_environment(binary,windows=True)
    assert env["ELMER_HOME"]==str(binary.parent.parent)
    assert env["PATH"].startswith(str(binary.parent)+";")
    assert dict(os.environ)==before
    assert elmer_environment(binary,windows=False)=={}


@pytest.mark.parametrize("failed",[False,True])
def test_recursive_copy_on_success_and_failure(tmp_path,monkeypatch,failed):
    monkeypatch.setenv("ANVIL_ELMER_WORK_ROOT",str(tmp_path/"runtime"))
    archive=tmp_path/"archive";archive.mkdir();report={}
    def run():
        with native_workspace(archive,report,short_path=True,root_env="ANVIL_ELMER_WORK_ROOT",recursive=True) as work:
            (work/"mesh").mkdir()
            (work/"mesh/solution.vtu").write_bytes(b"\x00\r\n\xff")
            (work/"solve.stdout.log").write_text("completion")
            if failed: raise SolveError("failed native process")
    if failed:
        with pytest.raises(SolveError,match="native process"):run()
    else:run()
    assert (archive/"mesh/solution.vtu").read_bytes()==b"\x00\r\n\xff"
    assert not Path(report["native_work_directory"]).exists()


@pytest.mark.parametrize("bad",["oversize","symlink"])
def test_recursive_bad_artifact_retains_workspace(tmp_path,monkeypatch,bad):
    from anvil import mystran_native
    monkeypatch.setenv("ANVIL_ELMER_WORK_ROOT",str(tmp_path/"runtime"))
    archive=tmp_path/"archive";archive.mkdir();report={}
    if bad=="oversize":monkeypatch.setattr(mystran_native,"MAX_FILE_BYTES",1)
    with pytest.raises(SolveError,match="retained"):
        with native_workspace(archive,report,short_path=True,root_env="ANVIL_ELMER_WORK_ROOT",recursive=True) as work:
            (work/"mesh").mkdir()
            p=work/"mesh/bad"
            if bad=="oversize":p.write_text("too big")
            else:
                external=tmp_path/"external";external.write_text("untouched")
                try:p.symlink_to(external)
                except OSError:pytest.skip("Platform disallows symbolic links")
    assert Path(report["retained_native_work_directory"]).exists()
    assert not (archive/"mesh/bad").exists()


@pytest.mark.parametrize("failure",["executable_changed","output_budget","completion","cancelled"])
def test_failed_native_cannot_publish_checked_success(tmp_path,monkeypatch,failure):
    from anvil import thermal_solid_native as native, mystran_native
    from anvil.thermal_solids import SolidThermalCase
    from anvil.thermal_solid_archives import read_thermal_solid_run
    fixture=Path(__file__).parent/"fixtures/thermal_solid_native/composite"
    case=SolidThermalCase.model_validate_json((fixture/"request.json").read_text())
    report=json.loads((fixture/"run.json").read_text())
    def execute(argv,cwd,timeout,label,**options):
        if label=="version":
            (cwd/"version.stdout.log").write_text("Version: 26.2\n")
            return
        options["on_start"]()
        for p in (fixture/"native").rglob("*"):
            if p.is_file():
                out=cwd/p.relative_to(fixture/"native");out.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(p,out)
        if failure=="output_budget":monkeypatch.setattr(mystran_native,"MAX_WORK_BYTES",1)
        if failure=="completion":(cwd/"solve.stdout.log").write_text("interrupted")
        if failure=="cancelled":raise SolveError("cancelled")
    monkeypatch.setattr(native.native,"_execute",execute)
    if failure=="executable_changed":
        hashes=iter(["a"*64,"b"*64])
        original_hash=native.native._hash
        monkeypatch.setattr(native.native,"_hash",lambda p: next(hashes) if Path(p)==Path(sys.executable).resolve() else original_hash(p))
    with pytest.raises(mystran_native.NativeCheckError) as error:
        native.solve_thermal_solid(case,tmp_path,executable=sys.executable)
    r=json.loads((error.value.directory/"run.json").read_text())
    assert not r["passed"]
    with pytest.raises(CaseError):read_thermal_solid_run(error.value.directory)
