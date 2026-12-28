import importlib
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest
from pydantic import ValidationError

from anvil import AnalysisCase, CaseError, SolveError, solve_case
from anvil.cases import rectangular_case
from anvil.integrations import integration_inventory
from anvil.io import read_case, write_case


@pytest.mark.parametrize("field,value", [
    ("schema_version", "2.0"), ("units", "mm-N-MPa"), ("analysis", "modal"),
    ("thickness_m", -1), ("thickness_m", float("nan")), ("unknown", 1),
    ("triangles", [(0, 2, 1)]), ("triangles", [(0, 1, 100)]),
    ("triangles", [(0, 1, 1)]), ("triangles", [(False, 1, 2)]),
    ("triangles", [(0.0, 1, 2)]),
    ("constraints", [{"node": 0, "ux": True}]),
    ("constraints", [{"node": 0, "ux": False, "uy": False}]),
    ("constraints", [{"node": 999, "ux": True, "uy": True}]),
    ("loads", [{"node": -1, "fx_n": 1}]),
    ("loads", [{"node": 999, "fx_n": 1}]),
    ("loads", [{"node": 1, "fy_n": float("inf")}]),
    ("material", {"young_modulus_pa": 0, "poisson_ratio": 0.3}),
    ("material", {"young_modulus_pa": 70e9, "poisson_ratio": 0.5}),
])
def test_unsupported_or_invalid_inputs_fail(field, value):
    data = rectangular_case(nx=1, ny=1).model_dump()
    data[field] = value
    with pytest.raises(ValidationError):
        AnalysisCase.model_validate(data)


def test_duplicate_degenerate_and_unused_nodes():
    data = rectangular_case(nx=1, ny=1).model_dump()
    variants = [dict(data, triangles=data["triangles"]*2),
                dict(data, nodes=data["nodes"] + [(2, 3)]),
                dict(data, nodes=[(0, 0), (1, 0), (2, 0), (3, 0)])]
    for value in variants:
        with pytest.raises(ValidationError):
            AnalysisCase.model_validate(value)


def test_disconnected_body_needs_its_own_supports():
    data = rectangular_case(nx=1, ny=1).model_dump()
    data["nodes"] += [(x + 2, y) for x, y in data["nodes"]]
    data["triangles"] += [tuple(i + 4 for i in tri) for tri in data["triangles"]]
    with pytest.raises(ValidationError, match="rigid-body"):
        AnalysisCase.model_validate(data)


def test_mutated_case_is_revalidated_before_backend_call():
    case = rectangular_case(nx=1, ny=1)
    case.triangles[0] = (0, 1, 99)
    with pytest.raises(ValidationError):
        solve_case(case)


def test_backend_injection_and_unknown_backend():
    case = rectangular_case(nx=1, ny=1)
    class HostBackend:
        def solve(self, current):
            assert current == case
            return "host-owned-result"
    assert solve_case(case, backend=HostBackend()) == "host-owned-result"
    with pytest.raises(CaseError, match="not implemented"):
        solve_case(case, backend="elmer")


def test_missing_optional_backend_has_install_hint(monkeypatch):
    module = importlib.import_module("anvil.backends.solidspy")
    def missing(name):
        raise module.PackageNotFoundError(name)
    monkeypatch.setattr(module, "version", missing)
    with pytest.raises(SolveError, match="pip install"):
        solve_case(rectangular_case(nx=1, ny=1))


def test_unverified_backend_version_fails(monkeypatch):
    module = importlib.import_module("anvil.backends.solidspy")
    monkeypatch.setattr(module, "version", lambda _: "99.0")
    with pytest.raises(SolveError, match="unverified"):
        solve_case(rectangular_case(nx=1, ny=1))


@pytest.mark.parametrize("updates", [{"nx": 0}, {"nx": 1.5}, {"ny": True}, {"nx": 100000},
                                     {"length_m": 0}, {"force_n": float("nan")}, {"mode": "thermal"}])
def test_plate_builder_rejects_invalid_inputs(updates):
    with pytest.raises((CaseError, ValidationError)):
        rectangular_case(**updates)


def test_case_round_trip_and_no_overwrite(tmp_path):
    case = rectangular_case(nx=2, ny=2)
    case.name = "Plate — tension / Δ"
    path = write_case(case, tmp_path/"case.json")
    assert json.loads(path.read_bytes().decode("utf-8"))["name"] == case.name
    assert read_case(path) == case
    with pytest.raises(FileExistsError):
        write_case(case, path)
    assert read_case(path) == case


@pytest.mark.parametrize("command", ["validate", "solve", "converge"])
def test_non_utf8_input_has_actionable_cli_error(tmp_path, capsys, command):
    from anvil.cli import main
    path = tmp_path/"cp1252.json"
    path.write_bytes('{"name":"Plate — tension"}'.encode("cp1252"))
    assert main([command, str(path)]) == 2
    error = capsys.readouterr().err
    assert "Save the file as UTF-8" in error
    assert "Traceback" not in error


def test_inventory_separates_candidates_from_implemented():
    entries = integration_inventory()
    assert len(entries) == 29
    assert [e["name"] for e in entries if e["status"] == "implemented"] == ["elmerfem", "MYSTRANSolver", "SolidsPy", "Gmsh", "PyCCX", "CalculiX", "PyVista", "VTK", "PyVistaQt", "Qt for Python", "meshio", "Trimesh"]
    assert next(e for e in entries if e["name"] == "MYSTRANSolver")["availability_state"] == "not_probed"
    elmer = next(e for e in entries if e["name"] == "elmerfem")
    assert elmer["availability_state"] == "not_probed" and not elmer["available"]
    assert "native batch passed" in elmer["note"] or "batch passed" in elmer["note"]
    assert next(e for e in entries if e["name"] == "featool-multiphysics")["status"] == "restricted"
    assert next(e for e in entries if e["name"] == "OpenRadioss")["archived"]
    assert all(not e["available"] for e in entries if e["status"] != "implemented")
    assert all(next(e for e in entries if e["name"] == name)["status"] == "partial" for name in ["precice", "python-bindings", "moose", "FEniCSx", "KratosMultiphysics"])


def test_core_import_is_headless_and_does_not_import_backends():
    code = "import sys,anvil; assert all(x not in sys.modules for x in ['tkinter','matplotlib','solidspy','scipy'])"
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1]/"src"))
    subprocess.run([sys.executable, "-c", code], check=True, env=env)


def test_schema_is_versioned():
    schema = AnalysisCase.model_json_schema()
    assert schema["properties"]["schema_version"]["const"] == "1.0"
    assert schema["additionalProperties"] is False
    json.dumps(schema, allow_nan=False)
