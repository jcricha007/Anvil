import copy
import json
import os
import numpy as np
import pytest
from anvil.fenics_coupling import (ThermalPairReference, expected_pair, audit_thermal_pair,
                                  run_thermal_pair, inspect_thermal_pair)
from anvil.models import CaseError


def outputs(c):
    temperature,flux=expected_pair(c)
    result=[]
    for name,start,length,k,initial in [("Dirichlet",0,c.left_length_m,c.left_conductivity_w_mk,c.left_temperature_k),
                                      ("Neumann",c.left_length_m,c.right_length_m,c.right_conductivity_w_mk,temperature)]:
        x=np.linspace(start,start+length,c.cells+1)
        result.append({"participant":name,"finalized":True,"core_version":"3.4.0","bindings_version":"3.4.0",
            "fenics_version":"0.11.0","checkpoints":c.windows,"rollbacks":c.windows,
            "positions_m":x.tolist(),"history":[{"time_s":i*c.time_window_s,
                "temperature_k":(initial-flux*(x-start)/k).tolist(),"interface_temperature_k":temperature,
                "heat_flux_w_m2":flux} for i in range(1,c.windows+1)]})
    return result


def test_analytic_pair_and_limits():
    c=ThermalPairReference()
    temperature,flux=expected_pair(c)
    assert temperature==pytest.approx(366.6666666667)
    assert flux==pytest.approx(-666.6666666667)
    assert audit_thermal_pair(c,*outputs(c))["passed"]
    with pytest.raises(ValueError):
        ThermalPairReference(left_conductivity_w_mk=100)
    with pytest.raises(ValueError):
        ThermalPairReference(left_temperature_k=400)


@pytest.mark.parametrize("damage",["field","flux","interface","coordinates","rollback","version"])
def test_pair_rejects_wrong_or_incomplete_outputs(damage):
    c=ThermalPairReference()
    left,right=outputs(c)
    if damage=="field": right["history"][0]["temperature_k"][2]+=5
    elif damage=="flux": right["history"][0]["heat_flux_w_m2"]*=1.1
    elif damage=="interface": right["history"][0]["interface_temperature_k"]+=5
    elif damage=="coordinates": right["positions_m"][1]+=0.02
    elif damage=="rollback": right["rollbacks"]=0
    else: right["fenics_version"]="0.10.0"
    if damage in {"field","flux","interface"}:
        assert not audit_thermal_pair(c,left,right)["passed"]
    else:
        with pytest.raises(CaseError): audit_thermal_pair(c,left,right)


@pytest.mark.skipif(os.environ.get("ANVIL_FENICS_PRECICE_TEST")!="1",reason="Opt-in native FEniCSx/preCICE pair")
@pytest.mark.parametrize("cells,reverse",[(4,False),(12,True)])
def test_real_native_thermal_pair(tmp_path,cells,reverse):
    c=ThermalPairReference(cells=cells,left_temperature_k=400 if reverse else 300,
                          right_temperature_k=300 if reverse else 400)
    folder,report=run_thermal_pair(c,tmp_path)
    assert report["passed"] and report["native_participants_executed"]
    assert inspect_thermal_pair(folder)["result"]["passed"]
    from anvil.engineering_runs import seal_run
    right=json.loads((folder/"Neumann.json").read_text())
    right["history"][0]["temperature_k"][1]+=5
    (folder/"Neumann.json").write_text(json.dumps(right))
    seal_run(folder,report)
    with pytest.raises(CaseError,match="reproduce"):
        inspect_thermal_pair(folder)


@pytest.mark.skipif(os.environ.get("ANVIL_FENICS_PRECICE_TEST")!="1",reason="Opt-in native pair")
def test_native_pair_at_supported_conditioning_boundary(tmp_path):
    c=ThermalPairReference(left_length_m=.01,right_length_m=.01,
        left_conductivity_w_mk=16,right_conductivity_w_mk=20,
        left_temperature_k=9999,right_temperature_k=10000,cells=128,windows=2)
    folder,report=run_thermal_pair(c,tmp_path)
    assert report["passed"]
    assert inspect_thermal_pair(folder)["result"]["passed"]
