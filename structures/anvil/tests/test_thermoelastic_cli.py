"""Public schemas, checked preparation, solver selection and request identity."""

from pathlib import Path
from queue import Queue
from unittest.mock import patch
import json
import pytest
from anvil.cli import main
from anvil.thermoelastic_solids import ThermoelasticCase
from anvil.thermoelastic_review import ThermoelasticReview
from anvil.thermoelastic_acceptance import benchmark_setup
from anvil.thermal_solid_archives import read_thermal_solid_run
from anvil.solid_jobs import solid_worker

FIXTURE=Path(__file__).parent/"fixtures/thermoelastic_native/composite"
THERMAL=Path(__file__).parent/"fixtures/thermal_solid_native/composite"


@pytest.mark.parametrize("kind",["thermoelastic-setup","thermoelastic-solid"])
def test_schema(kind,capsys):
    assert main(["schema",kind])==0
    assert json.loads(capsys.readouterr().out)["properties"]["kind"]["const"]==kind.replace("-","_")


def test_preparation_export_and_inspection(tmp_path,capsys):
    settings,*_=benchmark_setup(read_thermal_solid_run(THERMAL)["case"],"gradient_composite_coarse")
    setup=tmp_path/"settings.json";setup.write_text(settings.model_dump_json())
    request=tmp_path/"request.json"
    args=["prepare-thermoelastic-solid",str(THERMAL),"--settings",str(setup),"--output",str(request)]
    assert main(args)==0 and json.loads(capsys.readouterr().out)["status"]=="prepared"
    with patch("anvil.calculix._execute",side_effect=AssertionError("Export must not solve")):
        assert main(["export-thermoelastic-input",str(request),"--thermal-source",str(THERMAL),"--output",str(tmp_path)])==0
        report=json.loads(capsys.readouterr().out)
        assert report["status"]=="export_only"
        assert (Path(report["directory"])/"thermal-source.zip").is_file()
        assert main(["inspect-thermoelastic-run",str(FIXTURE)])==0
        assert len(json.loads(capsys.readouterr().out)["bodies"])==2
    assert main(["prepare-thermoelastic-solid",str(THERMAL),"--settings",str(setup),"--output",str(THERMAL/"forbidden.json")])==2
    assert not (THERMAL/"forbidden.json").exists()


def test_missing_native_is_explicit(tmp_path,capsys):
    for required,code in [(False,0),(True,1)]:
        args=["acceptance-thermoelastic-solids","--executable",str(tmp_path/"missing"),"--output",str(tmp_path)]
        assert main(args+(["--require-native"] if required else []))==code
        report=json.loads(capsys.readouterr().out)
        assert report["status"]=="native_unavailable" and not report["passed"]


def test_worker_replays_and_binds_both_inputs(tmp_path):
    request=ThermoelasticCase.model_validate_json((FIXTURE/"request.json").read_text())
    queue=Queue()
    with patch("anvil.thermoelastic_solids.solve_thermoelastic",return_value=FIXTURE) as solve:
        solid_worker(queue,"thermoelastic",request,tmp_path,{"executable":"chosen-ccx","thermal_directory":"selected-source"})
        action,path,value,error=queue.get_nowait()
        assert path==FIXTURE and isinstance(value,ThermoelasticReview) and error is None
        assert solve.call_args.args[1]=="selected-source" and solve.call_args.kwargs["executable"]=="chosen-ccx"
        request.reference_temperature_k += 1
        solid_worker(queue,"thermoelastic",request,tmp_path,{"thermal_directory":"selected-source"})
        _,path,value,error=queue.get_nowait()
        assert path is None and value is None and error is not None
