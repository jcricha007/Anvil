"""Independent thermal solutions, contracts and optional fresh native qualification."""

import json
import os
from pathlib import Path
import threading
import numpy as np
import pytest
from pydantic import ValidationError
from anvil.thermal_solids import SolidThermalCase
from anvil.thermal_solid_results import thermal_solid_result
from anvil.thermal_solid_meshing import ThermalBarRequest, validate_thermal_bar_case
from anvil.thermal_solid_native import elmer_solid_input_files, solve_thermal_solid
from anvil.thermal_solid_archives import read_thermal_solid_run
from anvil.models import CaseError

FIXTURE = Path(__file__).parent / "fixtures/thermal_solid_native/composite"


@pytest.fixture
def case():
    return SolidThermalCase.model_validate_json((FIXTURE/"request.json").read_text())


@pytest.mark.parametrize("mutation",["missing","duplicate","bool","conductivity","source","no_interface","interface_temperature",
    "no_anchor","zero_convection","overlap","unknown_region","conflicting","curved","name"])
def test_contract_refusals(case,mutation):
    d = case.model_dump()
    if mutation == "missing": d["bodies"][0]["elements"].pop()
    elif mutation == "duplicate": d["bodies"][1]["elements"].append(d["bodies"][0]["elements"][0])
    elif mutation == "bool": d["bodies"][0]["elements"][0] = True
    elif mutation == "conductivity": d["bodies"][0]["conductivity_w_mk"] = 0
    elif mutation == "source": d["bodies"][0]["heat_source_w_m3"] = float("nan")
    elif mutation == "no_interface": d["interfaces"] = []
    elif mutation == "interface_temperature": d["boundaries"][0]["region"] = "ymax"
    elif mutation == "no_anchor": d["boundaries"] = [dict(kind="heat_flux",region="xmin",inward_flux_w_m2=1)]
    elif mutation == "zero_convection": d["boundaries"] = [dict(kind="convection",region="xmin",coefficient_w_m2k=0,ambient_temperature_k=300)]
    elif mutation == "overlap": d["boundaries"].append(dict(kind="heat_flux",region="xmin",inward_flux_w_m2=1))
    elif mutation == "unknown_region": d["boundaries"][0]["region"] = "absent"
    elif mutation == "conflicting":
        # Subdivide one end into distinct faces sharing nodes, with inconsistent temperatures.
        faces = d["mesh"]["face_regions"].pop("xmin")
        d["mesh"]["face_regions"].update(end_a=faces[:1],end_b=faces[1:])
        d["boundaries"][0]["region"] = "end_a"
        d["boundaries"].append(dict(kind="temperature",region="end_b",temperature_k=301))
    elif mutation == "curved":
        n = d["mesh"]["tetrahedra"][0][4]
        x = list(d["mesh"]["nodes"][n]);x[0] += 1e-7;d["mesh"]["nodes"][n] = x
    else: d["bodies"][0]["name"] = "left\nEnd"
    with pytest.raises(ValidationError): SolidThermalCase.model_validate(d)


@pytest.mark.parametrize("conductivities",[(10,40),(40,10),(20,20)])
def test_composite_exact_solution_and_material_jump(case,conductivities):
    for b,k in zip(case.bodies,conductivities): b.conductivity_w_mk = k
    x = np.asarray(case.mesh.nodes)[:,0]
    a,b = conductivities
    q = 100/(.04/a+.06/b)
    T = 400-q*(np.minimum(x,.04)/a+np.maximum(x-.04,0)/b)
    r = thermal_solid_result(case,dict(temperature_k=T))
    assert r["passed"],r["checks"]
    np.testing.assert_allclose(np.asarray(r["ip_heat_flux_w_m2"]),np.broadcast_to([q,0,0],(len(case.mesh.tetrahedra),4,3)),atol=1e-7)
    assert r["interfaces"][0]["heat_into_a_w"] == pytest.approx(-q*.02**2)
    assert r["interfaces"][0]["heat_into_b_w"] == pytest.approx(q*.02**2)
    assert r["bodies"][0]["prescribed_temperature_heat_into_body_w"] == pytest.approx(q*.02**2)
    assert r["conduction_dissipation_w_k"] == pytest.approx(100*q*.02**2)
    case.bodies[0].conductivity_w_mk *= 2
    assert not thermal_solid_result(case,dict(temperature_k=T))["passed"]


@pytest.mark.parametrize("mode",["source","robin","uniform","flux"])
def test_quadratic_sources_robin_and_interface_contributions(case,mode):
    d = case.model_dump()
    for b in d["bodies"]: b.update(conductivity_w_mk=20,heat_source_w_m3=1e5 if mode in {"source","robin"} else 0)
    if mode in {"robin","uniform"}:
        d["boundaries"] = [dict(kind="convection",region=r,coefficient_w_m2k=100,ambient_temperature_k=300) for r in ["xmin","xmax","ymin","ymax","zmin","zmax"]]
        # A quadratic x-profile cannot satisfy lateral convection unless the
        # ambient matches it. For the source benchmark use only end convection;
        # uniform exercises natural BC contributions on shared interface nodes.
        if mode == "robin": d["boundaries"] = d["boundaries"][:2]
    else:
        d["boundaries"] = [dict(kind="temperature",region=r,temperature_k=300) for r in ["xmin","xmax"]]
        if mode == "flux": d["boundaries"][1] = dict(kind="heat_flux",region="xmax",inward_flux_w_m2=10000)
    c = SolidThermalCase.model_validate(d)
    x = np.array(c.mesh.nodes)[:,0]
    T = 300+500*x if mode == "flux" else (350 if mode == "robin" else 300)+ (1e5/40*x*(.1-x) if mode in {"source","robin"} else np.zeros_like(x))
    r = thermal_solid_result(c,dict(temperature_k=T))
    assert r["passed"],r["checks"]
    assert r["generated_heat_w"] == pytest.approx(4 if mode in {"source","robin"} else 0,abs=1e-10)
    assert r["interfaces"][0]["heat_into_a_w"] == pytest.approx(4 if mode == "flux" else .4 if mode in {"source","robin"} else 0,abs=1e-10)
    if mode == "robin": assert r["natural_boundary_heat_into_solid_w"] == pytest.approx(-4)
    # Interior nodal perturbation must fail the local equation gate even when
    # global heat balance alone could cancel the errors.
    T[len(T)//2] += .1
    assert not thermal_solid_result(c,dict(temperature_k=T))["passed"]


def test_recipe_and_native_input_binding(case):
    request = ThermalBarRequest.model_validate(case.mesh.provenance["recipe"])
    assert validate_thermal_bar_case(request,case) == case
    files = elmer_solid_input_files(case)
    assert all((FIXTURE/"native"/p).read_bytes() == s.encode("ascii") for p,s in files.items())
    assert "Binary Output = Logical True" in files["case.sif"]
    case.bodies[1].conductivity_w_mk *= 2
    with pytest.raises(CaseError,match="properties"): validate_thermal_bar_case(request,case)


def test_lateral_convection_and_source_at_shared_interface_nodes(case):
    d=case.model_dump()
    for b in d["bodies"]:b.update(conductivity_w_mk=20,heat_source_w_m3=1e5)
    d["boundaries"]=[dict(kind="convection",region="ymin",coefficient_w_m2k=100,ambient_temperature_k=300)]
    c=SolidThermalCase.model_validate(d)
    y=np.array(c.mesh.nodes)[:,1]
    # y=0 convects all generated heat; y=0.02 and all other faces are adiabatic.
    temperature=320+1e5/20*(.02*y-y*y/2)
    r=thermal_solid_result(c,dict(temperature_k=temperature))
    assert r["passed"],r["checks"]
    assert r["natural_boundary_heat_into_solid_w"]==pytest.approx(-4)
    assert r["interfaces"][0]["heat_into_a_w"]==pytest.approx(0,abs=1e-10)
    assert r["interfaces"][0]["heat_into_b_w"]==pytest.approx(0,abs=1e-10)


def test_native_seven_references(tmp_path):
    executable = os.environ.get("ANVIL_ELMER_EXECUTABLE")
    if not executable or os.environ.get("ANVIL_GMSH_TEST") != "1": pytest.skip("Set ANVIL_ELMER_EXECUTABLE and ANVIL_GMSH_TEST=1 for fresh thermal qualification")
    from anvil.thermal_solid_acceptance import thermal_solid_acceptance
    path,r = thermal_solid_acceptance(tmp_path,executable=executable)
    assert r["passed"],r
    assert len(r["benchmarks"]) == 7
    assert all(read_thermal_solid_run(path/b["directory"])["result"]["passed"] for b in r["benchmarks"])


def test_native_precancel_preserves_failed_archive(case,tmp_path):
    executable = os.environ.get("ANVIL_ELMER_EXECUTABLE")
    if not executable: pytest.skip("Set ANVIL_ELMER_EXECUTABLE")
    from anvil.mystran_native import NativeCheckError
    event = threading.Event(); event.set()
    with pytest.raises(NativeCheckError,match="cancel") as error:
        solve_thermal_solid(case,tmp_path,executable=executable,cancel_event=event)
    report = json.loads((error.value.directory/"run.json").read_text())
    assert not report["passed"] and not report["native_solver_executed"]
    with pytest.raises(CaseError): read_thermal_solid_run(error.value.directory)


def test_native_three_body_chain_with_recursive_short_workspace(case,tmp_path,monkeypatch):
    executable=os.environ.get("ANVIL_ELMER_EXECUTABLE")
    if not executable or os.environ.get("ANVIL_GMSH_TEST")!="1":pytest.skip("Set ANVIL_ELMER_EXECUTABLE and ANVIL_GMSH_TEST=1")
    from anvil import thermal_solid_native as native
    from anvil.thermal_solid_meshing import run_thermal_bar
    original=native.native_workspace
    monkeypatch.setenv("ANVIL_ELMER_WORK_ROOT",str(tmp_path/"short"))
    monkeypatch.setattr(native,"native_workspace",lambda *a,**kw:original(*a,**kw,short_path=True))
    data=case.mesh.provenance["recipe"]
    data["segments"].append(dict(name="third",length_m=.02,conductivity_w_mk=60))
    p=run_thermal_bar(ThermalBarRequest.model_validate(data),tmp_path,executable=executable)
    loaded=read_thermal_solid_run(p)
    assert loaded["report"]["native_work_policy"]=="isolated_short_path"
    assert not Path(loaded["report"]["native_work_directory"]).exists()
    r=loaded["result"]
    expected=100/(.04/10+.06/40+.02/60)*.02**2
    assert len(r["interfaces"])==2
    for interface in r["interfaces"]:
        assert interface["heat_into_a_w"]==pytest.approx(-expected,abs=1e-6)
        assert interface["heat_into_b_w"]==pytest.approx(expected,abs=1e-6)
