"""Independent discrete checks plus opt-in actual FEniCSx manufactured cases."""
import copy
import json
import os
import numpy as np
import pytest
from anvil.thermal import ThermalCase
from anvil.fenics_thermal import audit_result, solve_fenics_thermal, inspect_fenics_thermal
from anvil.models import CaseError


def plate(n=4, source=0.0):
    nodes = [(i / n, j / n) for j in range(n + 1) for i in range(n + 1)]
    triangles = []
    for j in range(n):
        for i in range(n):
            a = j * (n + 1) + i
            triangles.extend([(a, a + 1, a + n + 2), (a, a + n + 2, a + n + 1)])
    return ThermalCase.model_validate({
        "mesh": {"nodes": nodes, "triangles": triangles,
                 "node_regions": {"left": [j * (n + 1) for j in range(n + 1)],
                                  "right": [j * (n + 1) + n for j in range(n + 1)]}},
        "conductivity_w_mk": 10, "thickness_m": 0.1, "heat_source_w_m3": source,
        "temperatures": [{"region_kind": "nodes", "region": "left", "temperature_k": 300},
                         {"region_kind": "nodes", "region": "right", "temperature_k": 400}]})


def native(values):
    return {"backend": "fenicsx", "version": "0.11.0", "mpi_size": 1,
            "converged_reason": 4, "temperature_k": values}


def test_linear_patch_flux_and_reactions():
    c = plate()
    result = audit_result(c, native([300 + 100*x for x, y in c.mesh.nodes]))
    assert result["passed"]
    np.testing.assert_allclose(result["element_heat_flux_w_m2"],
                               np.tile([-1000, 0], (len(c.mesh.triangles), 1)), atol=1e-9)
    reactions = result["prescribed_heat_input_w"]
    assert sum(reactions[str(i)] for i in c.mesh.node_regions["left"]) == pytest.approx(-100)
    assert sum(reactions[str(i)] for i in c.mesh.node_regions["right"]) == pytest.approx(100)


@pytest.mark.parametrize("damage", ["free", "boundary", "nan", "negative", "version", "convergence"])
def test_reject_incomplete_or_wrong_fields(damage):
    c = plate()
    data = native([300 + 100*x for x, y in c.mesh.nodes])
    if damage == "free":
        data["temperature_k"][6] += 20
    elif damage == "boundary":
        data["temperature_k"][0] += 20
    elif damage == "nan":
        data["temperature_k"][0] = float("nan")
    elif damage == "negative":
        data["temperature_k"][0] = -1
    elif damage == "version":
        data["version"] = "0.10.0"
    else:
        data["converged_reason"] = -3
    if damage in {"free", "boundary"}:
        assert not audit_result(c, data)["passed"]
    else:
        with pytest.raises(CaseError):
            audit_result(c, data)


@pytest.mark.skipif(os.environ.get("ANVIL_FENICS_TEST") != "1", reason="Opt-in native FEniCSx 0.11.0 runtime")
@pytest.mark.parametrize("source", [0.0, 2000.0])
def test_native_manufactured_plate_and_archive(tmp_path, source):
    c = plate(n=8, source=source)
    folder, report = solve_fenics_thermal(c, tmp_path, timeout_s=180)
    assert report["passed"]
    result = inspect_fenics_thermal(folder)["result"]
    # Analytic 1D conduction with insulated horizontal edges:
    # T(x)=300+100*x+q/(2k)*x*(1-x). TRI3 converges to this solution.
    expected = np.array([300 + 100*x + source/20*x*(1-x) for x, y in c.mesh.nodes])
    error = np.max(np.abs(np.array(result["temperature_k"]) - expected))
    assert error < 1e-8
    assert result["generated_heat_w"] == pytest.approx(source*0.1)
    # Changing a temperature and resealing must still fail equation revalidation.
    from anvil.engineering_runs import seal_run
    data = json.loads((folder / "native-result.json").read_text())
    data["temperature_k"][10] += 20
    (folder / "native-result.json").write_text(json.dumps(data))
    seal_run(folder, report)
    with pytest.raises(CaseError, match="reproduce"):
        inspect_fenics_thermal(folder)


def test_normal_cli_routes_to_real_backend(tmp_path, monkeypatch, capsys):
    from anvil.cli import main
    from anvil import fenics_thermal_cli
    path = tmp_path / "case.json"
    path.write_text(plate().model_dump_json())
    seen = {}
    def solve(request, output, **options):
        seen.update(request=request, output=output, options=options)
        return tmp_path, {"passed": True}
    monkeypatch.setattr(fenics_thermal_cli, "solve_fenics_thermal", solve)
    assert main(["solve-fenics-thermal", str(path), "--timeout", "42"]) == 0
    assert seen["options"]["timeout_s"] == 42
    assert seen["request"]["conductivity_w_mk"] == 10
    assert json.loads(capsys.readouterr().out)["report"]["passed"]


@pytest.mark.skipif(os.environ.get("ANVIL_FENICS_TEST") != "1", reason="Opt-in native FEniCSx runtime")
def test_native_archive_rejects_drive_relative_inventory(tmp_path):
    folder, report = solve_fenics_thermal(plate(2), tmp_path)
    report["files"]["C:outside.json"] = "0" * 64
    (folder / "run.json").write_text(json.dumps(report))
    with pytest.raises(CaseError, match="Unsafe conduction archive path"):
        inspect_fenics_thermal(folder)


def test_tiny_conductivity_cannot_mask_wrong_temperature():
    request = plate().model_dump()
    request.update(conductivity_w_mk=1e-20, thickness_m=1e-20)
    c = ThermalCase.model_validate(request)
    data = native([300 + 100*x for x, y in c.mesh.nodes])
    assert audit_result(c, data)["passed"]
    data["temperature_k"][6] += 20
    assert not audit_result(c, data)["passed"]


def test_underflowing_conduction_is_not_qualified():
    request = plate().model_dump()
    request.update(conductivity_w_mk=1e-300, thickness_m=1e-300)
    c = ThermalCase.model_validate(request)
    with pytest.raises(CaseError, match="underflow"):
        audit_result(c, native([300 + 100*x for x, y in c.mesh.nodes]))


@pytest.mark.skipif(os.environ.get("ANVIL_FENICS_TEST") != "1", reason="Opt-in native runtime")
def test_reopen_accepts_roundoff_but_not_material_derived_changes(tmp_path):
    from anvil.engineering_runs import seal_run
    folder, report = solve_fenics_thermal(plate(2), tmp_path)
    path = folder / "result.json"
    data = json.loads(path.read_text())
    data["element_heat_flux_w_m2"][0][1] += 1e-11
    path.write_text(json.dumps(data))
    seal_run(folder, report)
    assert inspect_fenics_thermal(folder)["result"]["passed"]
    data["element_heat_flux_w_m2"][0][0] += 1
    path.write_text(json.dumps(data))
    seal_run(folder, report)
    with pytest.raises(CaseError, match="reproduce"):
        inspect_fenics_thermal(folder)


def test_disconnected_stiff_component_cannot_hide_free_node_error():
    c = ThermalCase.model_validate({
        "mesh": {"nodes": [(0,0),(1,0),(0,1),(2,0),(3,0),(2,1e-9)],
                 "triangles": [(0,1,2),(3,4,5)],
                 "node_regions": {"fixed": [0,1,3,4,5]}},
        "conductivity_w_mk": 10, "thickness_m": 0.1,
        "temperatures": [{"region_kind": "nodes", "region": "fixed", "temperature_k": 300}]})
    assert audit_result(c, native([300]*6))["passed"]
    assert not audit_result(c, native([300,300,999,300,300,300]))["passed"]
