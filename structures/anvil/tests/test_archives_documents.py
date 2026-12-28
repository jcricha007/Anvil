"""Portable result restoration, strict file routing and stable history axes."""

from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import numpy as np
import pytest
from pydantic import ValidationError

from anvil.archives import read_run
from anvil.documents import read_mesh_document
from anvil.io import export_run
from anvil.models import CaseError
from anvil.regions import build_region_case, read_mesh_project
from anvil.service import solve_case

EXAMPLES = Path(__file__).resolve().parents[1]/"examples"


@pytest.fixture(scope="module")
def project_run(tmp_path_factory):
    pytest.importorskip("solidspy")
    project=read_mesh_project(EXAMPLES/"tension-mesh-project.json")
    case=build_region_case(project)
    result=solve_case(case)
    root=tmp_path_factory.mktemp("saved-runs")
    folder=export_run(case,result,root,support_exclusion_distance_m=.02,mesh_project=project)
    return folder,project,case,result


@pytest.fixture
def archive(project_run,tmp_path):
    folder=tmp_path/"saved run — transfer"
    shutil.copytree(project_run[0],folder)
    return folder


def rewrite(folder,name,update):
    path=folder/name
    data=json.loads(path.read_text(encoding="utf-8"));update(data)
    path.write_text(json.dumps(data),encoding="utf-8")
    manifest_path=folder/"manifest.json"
    manifest=json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["files"][name]=hashlib.sha256(path.read_bytes()).hexdigest()
    manifest_path.write_text(json.dumps(manifest),encoding="utf-8")


def test_run_restore_keeps_case_result_project_and_filter(project_run):
    folder,project,case,result=project_run
    loaded=read_run(folder)
    assert loaded.case==case and loaded.result==result and loaded.mesh_project==project
    assert loaded.summary.support_exclusion_distance_m==.02
    assert read_run(folder/"manifest.json").result==result
    assert loaded.directory==folder.resolve()


def test_plain_run_and_historical_version(project_run,tmp_path):
    _,_,case,result=project_run
    old=result.model_copy(deep=True);old.application_version="0.2.0"
    folder=export_run(case,old,tmp_path)
    loaded=read_run(folder)
    assert loaded.mesh_project is None
    assert loaded.result.application_version=="0.2.0"
    # Unlisted files are never silently imported as verified payloads.
    (folder/"mesh-project.json").write_text("{}",encoding="utf-8")
    assert read_run(folder).mesh_project is None


def test_reader_does_not_import_or_call_solver_or_gui(project_run):
    folder=project_run[0]
    code='''import sys
from anvil import read_run
loaded=read_run(sys.argv[1])
assert loaded.result.max_von_mises_pa > 0
assert all(name not in sys.modules for name in ('tkinter','matplotlib','solidspy','scipy'))
'''
    env=dict(os.environ,PYTHONPATH=str(EXAMPLES.parent/"src"))
    subprocess.run([sys.executable,"-c",code,str(folder)],env=env,check=True)


@pytest.mark.parametrize("name",["case.json","result.json","summary.json","nodes.csv","elements.csv","mesh-project.json"])
def test_checksum_rejects_modified_payload(archive,name):
    with (archive/name).open("ab") as stream:stream.write(b" ")
    with pytest.raises(CaseError,match="Checksum mismatch"):
        read_run(archive)


@pytest.mark.parametrize("kind",["summary","result","project","manifest"])
def test_semantic_mismatch_rejected_even_after_rehash(archive,kind):
    if kind=="summary":rewrite(archive,"summary.json",lambda d:d.update(max_abs_ux_m=99))
    elif kind=="result":rewrite(archive,"result.json",lambda d:d.update(max_displacement_m=99))
    elif kind=="project":rewrite(archive,"mesh-project.json",lambda d:d["setup"]["edge_forces"][0].update(total_fx_n=999))
    else:
        path=archive/"manifest.json";d=json.loads(path.read_text(encoding="utf-8"));d["backend_version"]="different"
        path.write_text(json.dumps(d),encoding="utf-8")
    with pytest.raises(CaseError,match="match|compile"):
        read_run(archive)


def test_cross_platform_summary_roundoff_and_historical_wording(archive):
    rewrite(archive,"summary.json",lambda d:d.update(global_max_von_mises_pa=d["global_max_von_mises_pa"]*(1+1e-12),warnings=["Archived wording"]))
    loaded=read_run(archive)
    assert loaded.summary.warnings==["Archived wording"]


@pytest.mark.parametrize("bad_name",["../outside.json","/tmp/outside.json","C:\\outside.json","extra.json"])
def test_manifest_cannot_select_arbitrary_files(archive,bad_name):
    path=archive/"manifest.json";data=json.loads(path.read_text(encoding="utf-8"))
    data["files"][bad_name]="0"*64;path.write_text(json.dumps(data),encoding="utf-8")
    with pytest.raises(CaseError,match="Single-run manifest"):
        read_run(archive)


def test_missing_file_invalid_digest_and_linked_payload(archive,tmp_path):
    path=archive/"manifest.json";data=json.loads(path.read_text(encoding="utf-8"))
    data["files"]["nodes.csv"]="not a hash";path.write_text(json.dumps(data),encoding="utf-8")
    with pytest.raises(CaseError,match="Invalid SHA"):
        read_run(archive)
    data["files"]["nodes.csv"]=hashlib.sha256((archive/"nodes.csv").read_bytes()).hexdigest()
    path.write_text(json.dumps(data),encoding="utf-8")
    saved=(archive/"nodes.csv").read_bytes();(archive/"nodes.csv").unlink()
    with pytest.raises(CaseError,match="Missing or linked"):
        read_run(archive)
    target=tmp_path/"outside.csv";target.write_bytes(saved)
    try:(archive/"nodes.csv").symlink_to(target)
    except OSError:pytest.skip("Creating symlinks requires additional OS privileges")
    with pytest.raises(CaseError,match="Missing or linked"):
        read_run(archive)


def test_study_root_wrong_file_nonfinite_result_and_limits(archive,tmp_path,monkeypatch):
    with pytest.raises(CaseError,match="folder or its manifest"):
        read_run(archive/"case.json")
    study=tmp_path/"study";study.mkdir();(study/"manifest.json").write_text('{"schema_version":"1.0","stop_reason":"cancelled"}',encoding="utf-8")
    with pytest.raises(CaseError,match="individual run"):
        read_run(study)
    rewrite(archive,"result.json",lambda d:d["displacement_m"][0].__setitem__(0,float("nan")))
    with pytest.raises(ValidationError):read_run(archive)
    monkeypatch.setattr("anvil.archives.MAX_PAYLOAD_BYTES",2)
    with pytest.raises(CaseError,match="read limit"):read_run(archive)


def test_non_utf8_verified_json_has_clear_error(archive):
    path=archive/"summary.json";path.write_bytes(b"\x97")
    manifest=archive/"manifest.json";data=json.loads(manifest.read_text(encoding="utf-8"))
    data["files"]["summary.json"]=hashlib.sha256(path.read_bytes()).hexdigest()
    manifest.write_text(json.dumps(data),encoding="utf-8")
    with pytest.raises(CaseError,match="UTF-8 JSON"):read_run(archive)


def test_cli_inspect_run(archive,capsys):
    from anvil.cli import main
    assert main(["inspect-run",str(archive)])==0
    data=json.loads(capsys.readouterr().out)
    assert data["has_mesh_project"] and data["nodes"]==6 and data["elements"]==4
    assert data["summary"]["support_exclusion_distance_m"]==.02
    (archive/"result.json").unlink()
    assert main(["inspect-run",str(archive)])==2
    assert "Missing or linked" in capsys.readouterr().err


def test_mesh_project_routing_preserves_conditions_and_si_units(tmp_path):
    path=EXAMPLES/"tension-mesh-project.json"
    project=read_mesh_document(path,source_units="in")
    assert project==read_mesh_project(path)
    assert sum(l.fx_n for l in build_region_case(project).loads)==pytest.approx(1000)
    mesh=tmp_path/"mesh.json";mesh.write_text(project.mesh.model_dump_json(),encoding="utf-8")
    opened=read_mesh_document(mesh,source_units="mm")
    assert opened.mesh==project.mesh and opened.setup.edge_forces==[]
    assert read_mesh_document(EXAMPLES/"tension-regions-mm.msh",source_units="mm").mesh==project.mesh
    with pytest.raises(CaseError,match="explicitly"):
        read_mesh_document(EXAMPLES/"tension-regions-mm.msh")


@pytest.mark.parametrize("name,message",[("tension.json","Open case"),("tension-project-study.json","study request"),("cantilever-study.json","study request")])
def test_wrong_document_guidance(name,message):
    with pytest.raises(CaseError,match=message):read_mesh_document(EXAMPLES/name)


def test_malformed_project_never_falls_back_and_drops_assignments(tmp_path):
    data=read_mesh_project(EXAMPLES/"tension-mesh-project.json").model_dump()
    data["setup"]["edge_forces"][0]["region"]="missing"
    path=tmp_path/"bad.json";path.write_text(json.dumps(data),encoding="utf-8")
    with pytest.raises(ValidationError,match="unknown boundary-edge"):
        read_mesh_document(path)


def test_history_constant_and_variable_ranges(tmp_path):
    from matplotlib.figure import Figure
    from anvil.plotting import draw_study
    from anvil.project_studies import ProjectStudyRequest,run_project_study
    project=read_mesh_project(EXAMPLES/"tension-mesh-project.json")
    report=run_project_study(ProjectStudyRequest(project=project,metric="region_mean_ux_m",monitor_edge_region="right",max_levels=3)).report
    fig=Figure(figsize=(9,4));left,right=draw_study(fig,report)
    original=deepcopy(report.model_dump())
    assert np.ptp(left.get_ylim()) > .0001
    assert np.ptp(right.get_ylim()) > .01
    assert not left.yaxis.get_major_formatter().get_useOffset()
    np.testing.assert_allclose(left.lines[0].get_ydata(),[r.region_mean_ux_m*1000 for r in report.levels])
    fig.savefig(tmp_path/"constant-history.png")
    assert report.model_dump()==original
    varied=deepcopy(report)
    for i,row in enumerate(varied.levels):row.global_max_von_mises_pa=(i+1)*1e6
    _,right=draw_study(fig,varied)
    assert right.get_ylim()[0] < 1 and right.get_ylim()[1] > 3
