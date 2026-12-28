"""Headless entry points, worker identity, and native-unavailable reporting."""

import json
from pathlib import Path
from queue import Queue
from unittest.mock import patch
import pytest
from anvil.cli import main
from anvil.thermal_solid_meshing import ThermalBarRequest
from anvil.thermal_solids import SolidThermalCase
from anvil.thermal_solid_review import ThermalSolidReview
from anvil.solid_jobs import solid_worker

FIXTURE = Path(__file__).parent / "fixtures/thermal_solid_native/composite"


@pytest.mark.parametrize("kind", ["thermal-bar", "thermal-solid"])
def test_schema(kind, capsys):
    assert main(["schema", kind]) == 0
    assert json.loads(capsys.readouterr().out)["properties"]["kind"]["const"] == ("thermal_bar" if kind == "thermal-bar" else "steady_thermal_solid")


def test_export_inspect_and_missing_native(tmp_path, capsys):
    assert main(["export-thermal-solid-input", str(FIXTURE / "request.json"), "--output", str(tmp_path)]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "export_only"
    assert main(["inspect-thermal-solid-run", str(FIXTURE)]) == 0
    assert len(json.loads(capsys.readouterr().out)["bodies"]) == 2
    for required, code in [(False, 0), (True, 1)]:
        args = ["acceptance-thermal-solids", "--executable", str(tmp_path / "absent-elmer"), "--output", str(tmp_path)]
        assert main(args + (["--require-native"] if required else [])) == code
        report = json.loads(capsys.readouterr().out)
        assert report["status"] == "native_unavailable" and not report["passed"]


@pytest.mark.parametrize("action", ["thermal-solid", "thermal-bar"])
def test_worker_replays_and_binds_the_submitted_request(tmp_path, action):
    case = SolidThermalCase.model_validate_json((FIXTURE / "request.json").read_text())
    request = ThermalBarRequest.model_validate(case.mesh.provenance["recipe"]) if action == "thermal-bar" else case
    target = "anvil.thermal_solid_meshing.run_thermal_bar" if action == "thermal-bar" else "anvil.thermal_solid_native.solve_thermal_solid"
    queue = Queue()
    with patch(target, return_value=FIXTURE) as run:
        solid_worker(queue, action, request, tmp_path, {"executable": "chosen-elmer"})
        _, path, value, error = queue.get_nowait()
        assert path == FIXTURE and isinstance(value, ThermalSolidReview) and error is None
        assert run.call_args.kwargs["executable"] == "chosen-elmer"
        if action == "thermal-bar": request.segments[0].conductivity_w_mk *= 2
        else: request.bodies[0].conductivity_w_mk *= 2
        solid_worker(queue, action, request, tmp_path, {})
        _, path, value, error = queue.get_nowait()
        assert path is None and value is None and error is not None
