"""Headless entry points, worker identity, and native-unavailable reporting."""

import json
from pathlib import Path
from queue import Queue
from unittest.mock import patch
import pytest
from anvil.cli import main
from anvil.assembly_meshing import BondedBarRequest
from anvil.assemblies import BondedAssemblyCase
from anvil.assembly_review import AssemblyReview
from anvil.solid_jobs import solid_worker

FIXTURE = Path(__file__).parent / "fixtures/assembly_native/two_material"


@pytest.mark.parametrize("kind", ["bonded-bar", "bonded-assembly"])
def test_schema(kind, capsys):
    assert main(["schema", kind]) == 0
    assert json.loads(capsys.readouterr().out)["properties"]["kind"]["const"] == kind.replace("-", "_")


def test_export_inspect_and_missing_native(tmp_path, capsys):
    pytest.importorskip("pyccx")
    assert main(["export-assembly-input", str(FIXTURE / "request.json"), "--output", str(tmp_path)]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "export_only"
    assert main(["inspect-assembly-run", str(FIXTURE)]) == 0
    assert len(json.loads(capsys.readouterr().out)["bodies"]) == 2
    for required, code in [(False, 0), (True, 1)]:
        args = ["acceptance-assemblies", "--executable", str(tmp_path / "absent-ccx"), "--output", str(tmp_path)]
        assert main(args + (["--require-native"] if required else [])) == code
        report = json.loads(capsys.readouterr().out)
        assert report["status"] == "native_unavailable" and not report["passed"]


@pytest.mark.parametrize("action", ["assembly", "assembly-bar"])
def test_worker_replays_and_binds_the_submitted_request(tmp_path, action):
    pytest.importorskip("pyccx")
    case = BondedAssemblyCase.model_validate_json((FIXTURE / "request.json").read_text())
    request = BondedBarRequest.model_validate(case.mesh.provenance["recipe"]) if action == "assembly-bar" else case
    target = "anvil.assembly_meshing.run_bonded_bar" if action == "assembly-bar" else "anvil.assemblies.solve_assembly"
    queue = Queue()
    with patch(target, return_value=FIXTURE) as run:
        solid_worker(queue, action, request, tmp_path, {"executable": "chosen-ccx"})
        _, path, value, error = queue.get_nowait()
        assert path == FIXTURE and isinstance(value, AssemblyReview) and error is None
        assert run.call_args.kwargs["executable"] == "chosen-ccx"
        if action == "assembly-bar": request.segments[0].material.young_modulus_pa *= 2
        else: request.bodies[0].material.young_modulus_pa *= 2
        solid_worker(queue, action, request, tmp_path, {})
        _, path, value, error = queue.get_nowait()
        assert path is None and value is None and error is not None
