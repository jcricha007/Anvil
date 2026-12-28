"""Refinement geometry, conserved loads, nested FEM spaces, and archive integrity."""

from copy import deepcopy
import hashlib
import json
from pathlib import Path

import numpy as np
import pytest
from pydantic import ValidationError

from anvil import CaseError, solve_case
from anvil.cli import main
from anvil.io import case_digest, export_project_study
from anvil.project_studies import ProjectStudyRequest, ProjectStudyResult, run_project_study
from anvil.refinement import mesh_digest, mesh_edges, refine_project, refinement_counts
from anvil.regions import MeshProject, build_region_case, read_mesh_project

EXAMPLES = Path(__file__).resolve().parents[1]/"examples"


@pytest.fixture
def project():
    return read_mesh_project(EXAMPLES/"tension-mesh-project.json")


def areas(mesh):
    p = np.asarray(mesh.nodes)[mesh.triangles]
    a, b = p[:, 1]-p[:, 0], p[:, 2]-p[:, 0]
    return (a[:, 0]*b[:, 1]-a[:, 1]*b[:, 0])/2


def resultant(case):
    f = np.zeros((len(case.nodes), 2))
    for load in case.loads:
        f[load.node] += (load.fx_n, load.fy_n)
    xy = np.asarray(case.nodes)
    return np.r_[f.sum(axis=0), np.sum(xy[:, 0]*f[:, 1]-xy[:, 1]*f[:, 0])]


def test_refinement_conforming_geometry_regions_and_lineage(project):
    snapshot = project.model_dump()
    child, mapping = refine_project(project)
    assert project.model_dump() == snapshot
    assert refinement_counts(project.mesh) == (15, 16)
    assert len(child.mesh.nodes) == 15 and len(child.mesh.triangles) == 16
    assert mapping.midpoint_edges == mesh_edges(project.mesh)
    assert mapping.parent_mesh_sha256 == mesh_digest(project.mesh)
    assert mapping.child_mesh_sha256 == mesh_digest(child.mesh)
    assert child.mesh.nodes[:6] == project.mesh.nodes
    for i, (a, b) in enumerate(mapping.midpoint_edges):
        assert child.mesh.nodes[6+i] == pytest.approx((np.asarray(project.mesh.nodes[a])+project.mesh.nodes[b])/2)
    np.testing.assert_allclose(areas(child.mesh), np.repeat(areas(project.mesh)/4, 4))
    assert np.sum(areas(child.mesh)) == pytest.approx(.05)
    assert child.mesh.node_regions == project.mesh.node_regions
    assert child.mesh.element_regions["domain"] == list(range(16))
    assert len(child.mesh.edge_regions["right"]) == 4
    assert len(child.mesh.edge_regions["left"]) == 4
    assert child.mesh.source is None and child.mesh.source_node_ids == [] and child.mesh.source_triangle_ids == []
    # One shared midpoint for the interior diagonal, no duplicate interface nodes.
    assert len(set(child.mesh.nodes)) == 15
    child.mesh.node_regions["anchor"].append(1)
    assert project.mesh.node_regions["anchor"] == [0]


def test_edge_conditions_expand_and_discrete_nodes_do_not(project):
    data = project.model_dump()
    data["mesh"]["node_regions"]["points"] = [0, 4, 5]
    data["setup"]["supports"].append(dict(name="discrete uy",region_kind="nodes",region="points",ux=False,uy=True))
    data["setup"]["edge_forces"][0].update(total_fx_n=570,total_fy_n=-132)
    data["setup"]["edge_tractions"] = [dict(name="traction",region="right",tx_pa=12000,ty_pa=85000)]
    data["setup"]["point_forces"] = [dict(name="point loads",region="points",fx_n_per_node=3,fy_n_per_node=-9)]
    current = MeshProject.model_validate(data)
    expected = resultant(build_region_case(current))
    for _ in range(3):
        current, _ = refine_project(current)
        case = build_region_case(current)
        np.testing.assert_allclose(resultant(case), expected, rtol=1e-13, atol=1e-12)
        assert current.setup == MeshProject.model_validate(data).setup
        assert current.mesh.node_regions["points"] == [0,4,5]
        assert {c.node for c in case.constraints if c.uy} == {0,4,5}
        edge_nodes = {n for edge in current.mesh.edge_regions["left"] for n in edge}
        assert {c.node for c in case.constraints if c.ux} == edge_nodes


def test_preflight_budget_rejects_before_constructing_child(monkeypatch):
    from anvil.cases import rectangular_case
    from anvil.mesh import MeshDefinition
    case = rectangular_case(nx=100,ny=60)
    project = MeshProject(mesh=MeshDefinition(nodes=case.nodes,triangles=case.triangles))
    assert refinement_counts(project.mesh)[1] == 48000
    def forbidden(*a, **k):
        raise AssertionError("Child allocation must not begin")
    monkeypatch.setattr("anvil.refinement.MeshDefinition", forbidden)
    with pytest.raises(CaseError,match="not allocated"):
        refine_project(project)


@pytest.fixture(scope="module")
def tension_run():
    pytest.importorskip("solidspy")
    return run_project_study(ProjectStudyRequest(project=read_mesh_project(EXAMPLES/"tension-mesh-project.json"),
        metric="region_mean_ux_m",monitor_edge_region="right",max_levels=3,tolerance_relative=1e-8))


def test_exact_patch_three_levels_and_boundary_work(tension_run):
    run = tension_run
    assert run.report.stop_reason == "tolerance_met"
    assert [(r.nodes,r.elements) for r in run.report.levels] == [(6,4),(15,16),(45,64)]
    assert run.report.request.project.mesh.source is not None
    for project, case, result, row in zip(run.projects,run.cases,run.results,run.report.levels):
        xy = np.asarray(case.nodes)
        exact = np.column_stack((2e6/70e9*xy[:,0],-.33*2e6/70e9*xy[:,1]))
        np.testing.assert_allclose(result.displacement_m,exact,rtol=1e-9,atol=1e-15)
        np.testing.assert_allclose(result.element_stress_pa,np.tile([2e6,0,0],(len(case.triangles),1)),rtol=1e-9,atol=1e-5)
        assert row.region_mean_ux_m == pytest.approx(2e6/70e9*.5,rel=1e-9)
        assert row.region_mean_uy_m == pytest.approx(-.33*2e6/70e9*.05,rel=1e-9)
        assert row.strain_energy_j == pytest.approx(.5*1000*row.region_mean_ux_m,rel=1e-9)
        assert row.force_balance_relative < 1e-9 and row.moment_balance_relative < 1e-9
        np.testing.assert_allclose(resultant(case),[1000,0,-50],atol=1e-10)


def test_cantilever_nested_space_energy_and_work():
    pytest.importorskip("solidspy")
    project = read_mesh_project(EXAMPLES/"tension-mesh-project.json")
    data = project.model_dump()
    data["setup"]["supports"] = [dict(name="clamp",region_kind="edges",region="left",ux=True,uy=True)]
    data["setup"]["edge_forces"] = [dict(name="end force",region="right",total_fy_n=-100)]
    run = run_project_study(ProjectStudyRequest(project=MeshProject.model_validate(data),metric="region_mean_uy_m",
        monitor_edge_region="right",max_levels=3,tolerance_relative=1e-8))
    assert run.report.stop_reason == "level_limit"
    energy = [r.strain_energy_j for r in run.report.levels]
    assert energy[0] < energy[1] < energy[2]
    for row in run.report.levels:
        assert row.strain_energy_j == pytest.approx(.5*(-100)*row.region_mean_uy_m,rel=1e-10)
    assert abs(run.report.levels[2].region_mean_uy_m) > abs(run.report.levels[0].region_mean_uy_m)


@pytest.mark.parametrize("metric", ["max_displacement_m","max_abs_ux_m","max_abs_uy_m","strain_energy_j","region_mean_uy_m"])
def test_metrics_and_zero_response(project,metric):
    pytest.importorskip("solidspy")
    project.setup.edge_forces[0].total_fx_n = 0
    run = run_project_study(ProjectStudyRequest(project=project,metric=metric,monitor_edge_region="right",max_levels=3))
    assert run.report.stop_reason == "tolerance_met"
    assert getattr(run.report.levels[-1],metric) == 0
    assert any("metric is zero" in s for s in run.report.warnings)


def test_cancellation_and_snapshot_isolation(project):
    pytest.importorskip("solidspy")
    request = ProjectStudyRequest(project=project,max_levels=3)
    empty = run_project_study(request,cancelled=lambda:True)
    assert empty.report.stop_reason == "cancelled" and empty.cases == []
    calls=[]
    def progress(row):
        calls.append(row.level)
        row.nodes = 999
        request.project.setup.edge_forces[0].total_fx_n = 9999
    stopped = run_project_study(request,progress=progress,cancelled=lambda:bool(calls))
    assert stopped.report.stop_reason == "cancelled" and len(stopped.cases) == 1
    assert stopped.report.levels[0].nodes == 6
    assert stopped.report.request.project.setup.edge_forces[0].total_fx_n == 1000


def test_mesh_limit_stops_before_refining(project,monkeypatch):
    pytest.importorskip("solidspy")
    monkeypatch.setattr("anvil.project_studies.refinement_fits",lambda mesh:False)
    # Production count validation must reject a false mesh-limit claim.
    with pytest.raises(ValidationError,match="requires the next mesh"):
        run_project_study(ProjectStudyRequest(project=project,max_levels=3))


def test_actual_mesh_limit_after_base_level():
    pytest.importorskip("solidspy")
    from anvil.cases import rectangular_case
    from anvil.mesh import MeshDefinition,select_coordinate_region
    case=rectangular_case(nx=100,ny=60,mode="tension",force_n=1000)
    mesh=MeshDefinition(nodes=case.nodes,triangles=case.triangles)
    for name,x in (("left",0),("right",.5)):
        mesh=select_coordinate_region(mesh,name=name,kind="edges",axis="x",value_m=x,tolerance_m=1e-10)
    mesh.node_regions["anchor"]=[0]
    setup=read_mesh_project(EXAMPLES/"tension-mesh-project.json").setup
    run=run_project_study(ProjectStudyRequest(project=MeshProject(mesh=mesh,setup=setup),max_levels=8))
    assert run.report.stop_reason == "mesh_limit" and len(run.results) == 1
    assert run.refinements == []


@pytest.mark.parametrize("settings,match", [
    (dict(metric="region_mean_ux_m"),"requires a named"),
    (dict(monitor_edge_region="missing"),"Unknown monitor"),
    (dict(max_levels=2),"greater than or equal"),
    (dict(tolerance_relative=0),"greater than 0"),
])
def test_invalid_requests(project,settings,match):
    with pytest.raises(ValidationError,match=match):
        ProjectStudyRequest(project=project,**settings)


def test_archive_roundtrip_and_recursive_checksums(tension_run,tmp_path):
    folder=export_project_study(tension_run,tmp_path)
    report=ProjectStudyResult.model_validate_json((folder/"project-study.json").read_text(encoding="utf-8"))
    assert report == tension_run.report
    index=json.loads((folder/"levels.json").read_text(encoding="utf-8"))
    assert len(index)==3 and index[0]["refinement"] is None
    for item,case in zip(index,tension_run.cases):
        restored=read_mesh_project(folder/item["directory"]/"mesh-project.json")
        assert case_digest(build_region_case(restored)) == case_digest(case)
    manifest=json.loads((folder/"manifest.json").read_text(encoding="utf-8"))
    for path,digest in manifest["files"].items():
        assert hashlib.sha256((folder/path).read_bytes()).hexdigest() == digest
    assert "refinements/level-003.json" in manifest["files"]
    assert read_mesh_project(folder/"base-project.json").mesh.source.sha256 == tension_run.projects[0].mesh.source.sha256


@pytest.mark.parametrize("change",["recipe","row","project","lineage","count","result"])
def test_archive_rejects_mutations_before_directory(tension_run,tmp_path,change):
    run=deepcopy(tension_run)
    if change=="recipe":run.report.request.project.setup.edge_forces[0].total_fx_n=800
    elif change=="row":run.report.levels[-1].global_max_von_mises_pa=1
    elif change=="project":run.projects[-1].name="edited"
    elif change=="lineage":run.refinements[-1].midpoint_edges.reverse()
    elif change=="count":run.projects.pop()
    else:run.results[-1].displacement_m.pop()
    with pytest.raises((CaseError,ValidationError)):
        export_project_study(run,tmp_path/"rejected")
    assert not (tmp_path/"rejected").exists()


def test_empty_cancelled_archive(project,tmp_path):
    run=run_project_study(ProjectStudyRequest(project=project),cancelled=lambda:True)
    folder=export_project_study(run,tmp_path)
    assert (folder/"base-project.json").exists()
    assert json.loads((folder/"levels.json").read_text(encoding="utf-8")) == []


def test_cli_project_study_and_history_plot(tension_run,tmp_path,capsys):
    assert main(["converge-project",str(EXAMPLES/"tension-project-study.json"),"--output",str(tmp_path)]) == 0
    payload=json.loads(capsys.readouterr().out)
    assert payload["stop_reason"]=="tolerance_met" and payload["completed_levels"]==3
    assert main(["schema","project-study"])==0
    assert "ProjectStudyRequest" == json.loads(capsys.readouterr().out)["title"]
    bad=tmp_path/"bad.json";bad.write_bytes(b'\x97')
    assert main(["converge-project",str(bad)])==2
    assert "UTF-8" in capsys.readouterr().err
    from matplotlib.figure import Figure
    from anvil.plotting import draw_study
    fig=Figure(figsize=(9,4));draw_study(fig,tension_run.report);fig.savefig(tmp_path/"history.png")
    assert "Region mean ux" in fig.axes[0].get_ylabel()
