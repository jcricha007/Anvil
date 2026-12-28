"""Independent mechanics checks and opt-in genuine native Kratos acceptance."""
import copy
import json
import os
import numpy as np
import pytest
from anvil.cases import rectangular_case
from anvil.kratos_native import PACKAGES, recover_kratos_result, run_kratos, inspect_kratos_run, validated_case
from anvil.models import SolveError, CaseError


def analytic_tension(case):
    points=np.asarray(case.nodes)
    length,height=np.ptp(points,axis=0)
    total=sum(load.fx_n for load in case.loads)
    stress=total/(height*case.thickness_m)
    strain=stress/case.material.young_modulus_pa
    u=np.column_stack([strain*points[:,0],-case.material.poisson_ratio*strain*points[:,1]])
    reactions=np.zeros_like(u)
    left=sorted([i for i,p in enumerate(points) if p[0]==0],key=lambda i:points[i,1])
    for i,node in enumerate(left): reactions[node,0]=-total/(len(left)-1)*(0.5 if i in [0,len(left)-1] else 1)
    return {"backend":"kratos","packages":PACKAGES,"kernel_version":"10.4.4-test-fixture","completed":True,
        "element_type":"SmallDisplacementElement2D3N","constitutive_law":"LinearElasticPlaneStress2DLaw",
        "coordinates":"global_XY","strain_shear":"engineering_gamma_xy","displacement_m":u.tolist(),
        "reaction_n":reactions.tolist(),"strain_at_integration_points":[[[strain,-case.material.poisson_ratio*strain,0]] for _ in case.triangles],
        "stress_at_integration_points_pa":[[[stress,0,0]] for _ in case.triangles]}


def test_analytic_constant_stress_audit():
    c=rectangular_case(mode="tension",force_n=100,nx=4,ny=2)
    result,checks=recover_kratos_result(c,analytic_tension(c))
    assert max(checks.values())<1e-12
    assert result.backend=="kratos"
    assert result.max_von_mises_pa==pytest.approx(200000)


@pytest.mark.parametrize("damage",["displacement","reaction","stress","strain","version","missing"])
def test_bad_native_fields_rejected(damage):
    c=rectangular_case(mode="tension",force_n=100,nx=2,ny=2)
    data=analytic_tension(c)
    if damage=="displacement": data["displacement_m"][4][0]*=1.1
    elif damage=="reaction": data["reaction_n"][0][0]+=10
    elif damage=="stress": data["stress_at_integration_points_pa"][0][0][0]*=1.1
    elif damage=="strain": data["strain_at_integration_points"][0][0][0]*=1.1
    elif damage=="version": data["packages"]={}
    else: data["stress_at_integration_points_pa"]=[]
    with pytest.raises(SolveError): recover_kratos_result(c,data)


def test_native_budget_is_explicit():
    with pytest.raises(CaseError,match="2000"):
        validated_case(rectangular_case(nx=1000,ny=1))


def test_tiny_stiffness_does_not_mask_bad_fields():
    c=rectangular_case(mode="tension",force_n=1e-30,young_modulus_pa=1e-20,thickness_m=1e-20,nx=2,ny=2)
    data=analytic_tension(c)
    assert recover_kratos_result(c,data)[1]["free_equilibrium_relative"]<1e-12
    data["displacement_m"][4][0]*=1.1
    with pytest.raises(SolveError): recover_kratos_result(c,data)


@pytest.mark.skipif(os.environ.get("ANVIL_KRATOS_TEST")!="1",reason="Opt-in native Kratos10.4.4 runtime")
@pytest.mark.parametrize("mode,force",[("tension",100),("tension",-100),("cantilever",-100),("tension",0)])
def test_real_native_solve_reopen_and_tamper(tmp_path,mode,force):
    c=rectangular_case(mode=mode,force_n=force,nx=6,ny=3)
    folder,result,report=run_kratos(c,tmp_path)
    assert report["passed"] and inspect_kratos_run(folder)["result"].backend=="kratos"
    if mode=="tension":
        expected=analytic_tension(c)
        np.testing.assert_allclose(result.displacement_m,expected["displacement_m"],atol=1e-15,rtol=1e-8)
    from anvil.engineering_runs import seal_run
    raw=json.loads((folder/"native-result.json").read_text())
    raw["displacement_m"][8][0]+=1e-6
    (folder/"native-result.json").write_text(json.dumps(raw),encoding="utf-8")
    seal_run(folder,report)
    with pytest.raises(SolveError): inspect_kratos_run(folder)


@pytest.mark.skipif(os.environ.get("ANVIL_KRATOS_TEST")!="1",reason="Opt-in native runtime")
def test_standard_backend_and_export_roundtrip(tmp_path,monkeypatch):
    from anvil.service import solve_case
    from anvil.backends.kratos import KratosBackend
    from anvil.io import export_run
    from anvil.archives import read_run
    c=rectangular_case(mode="tension",force_n=100,nx=2,ny=2)
    result=solve_case(c,backend=KratosBackend(diagnostics_root=tmp_path))
    folder=export_run(c,result,tmp_path)
    assert read_run(folder).result.backend=="kratos"


@pytest.mark.skipif(os.environ.get("ANVIL_KRATOS_TEST")!="1",reason="Opt-in native runtime")
def test_native_rotation_and_duplicate_load_invariance(tmp_path):
    from anvil.models import AnalysisCase
    c=rectangular_case(mode="cantilever",force_n=-100,nx=4,ny=2)
    _,a,_=run_kratos(c,tmp_path)
    angle=np.deg2rad(37)
    Q=np.array([[np.cos(angle),-np.sin(angle)],[np.sin(angle),np.cos(angle)]])
    data=c.model_dump()
    data["nodes"]=(np.asarray(c.nodes)@Q.T+np.array([1.2,-.7])).tolist()
    loads=[]
    for load in c.loads:
        f=Q@np.array([load.fx_n,load.fy_n])/2
        loads.extend([{"node":load.node,"fx_n":float(f[0]),"fy_n":float(f[1])}]*2)
    data["loads"]=loads
    _,b,_=run_kratos(AnalysisCase.model_validate(data),tmp_path)
    np.testing.assert_allclose(b.displacement_m,np.asarray(a.displacement_m)@Q.T,atol=1e-13,rtol=1e-8)
    np.testing.assert_allclose(b.element_von_mises_pa,a.element_von_mises_pa,atol=1e-6,rtol=1e-8)


def test_cli_selects_kratos_python_without_eager_import():
    import sys
    from argparse import Namespace
    from anvil.cli import _selected_backend
    backend=_selected_backend(Namespace(backend="kratos",executable="native-python",timeout=42,output="runs"))
    assert backend.python=="native-python" and backend.timeout_s==42
    assert "KratosMultiphysics" not in sys.modules


@pytest.mark.skipif(os.environ.get("ANVIL_KRATOS_TEST")!="1",reason="Opt-in native runtime")
def test_fully_constrained_native_case(tmp_path):
    from anvil.models import AnalysisCase
    c=AnalysisCase.model_validate({"material":{"young_modulus_pa":70e9,"poisson_ratio":.3},"thickness_m":.01,
        "nodes":[[0,0],[1,0],[0,1]],"triangles":[[0,1,2]],
        "constraints":[{"node":i,"ux":True,"uy":True} for i in range(3)],
        "loads":[{"node":1,"fx_n":10,"fy_n":20}]})
    _,result,_=run_kratos(c,tmp_path)
    np.testing.assert_array_equal(result.displacement_m,np.zeros((3,2)))
    np.testing.assert_allclose(result.reaction_n[1],[-10,-20])


@pytest.mark.skipif(os.environ.get("ANVIL_KRATOS_TEST")!="1",reason="Opt-in native runtime")
def test_native_mesh_study_keeps_kratos_provenance(tmp_path,monkeypatch):
    from anvil.cases import PlateDefinition
    from anvil.studies import StudyRequest,run_mesh_study
    from anvil.io import export_study
    monkeypatch.chdir(tmp_path)
    request=StudyRequest(backend="kratos",plate=PlateDefinition(mode="tension",force_n=100,nx=2,ny=1),max_levels=3)
    study=run_mesh_study(request)
    assert study.report.stop_reason=="tolerance_met"
    assert len(study.report.levels)==3
    assert all(row.backend=="kratos" and row.backend_version=="10.4.4" for row in study.report.levels)
    assert export_study(study,tmp_path).is_dir()
