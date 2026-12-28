"""Deck mapping and textbook FEM checks. These do not execute native MYSTRAN."""

import hashlib
import json
from pathlib import Path

import numpy as np
import pytest

from anvil.cases import rectangular_case
from anvil.cli import main
from anvil.io import case_digest, read_case
from anvil.models import AnalysisCase, CaseError
from anvil.mystran import export_mystran, render_mystran_deck, _real
from anvil.regions import build_region_case, read_mesh_project

EXAMPLES = Path(__file__).resolve().parents[1]/"examples"


def read_cards(text):
    """Test consumer of the documented two-line, 16-column input format."""
    lines = text.splitlines()
    start = lines.index("BEGIN BULK") + 1
    cards = {}
    for i in range(start, len(lines)-1, 2):
        first, second = lines[i:i+2]
        assert len(first) == len(second) == 80
        assert first[72:80] == second[:8]
        assert first[72] == "*" and second[72:] == " "*8
        fields = [row[j:j+16].strip() for row in (first, second) for j in (8, 24, 40, 56)]
        cards.setdefault(first[:8].strip().removesuffix("*"), []).append(fields)
    assert lines[-1] == "ENDDATA"
    return cards


@pytest.mark.parametrize("value", [0., -0., 1., -100., 70e9, 0.33, -0.999999,
    1.23456789012345e-80, -1.23456789012345e100, 1e-300, 1e300])
def test_real_field_precision(value):
    token = _real(value)
    assert len(token) <= 16 and ("." in token or "E" in token)
    assert float(token) == pytest.approx(value, rel=1e-9, abs=0)


def test_deck_maps_ids_membrane_properties_and_supports():
    case = rectangular_case(nx=2, ny=1, mode="tension", force_n=1234.56789)
    text = render_mystran_deck(case)
    assert text == render_mystran_deck(case)
    assert "SOL 1\nCEND" in text and "SPC = 1" in text and "  LOAD = 2" in text
    assert case_digest(case) in text
    cards = read_cards(text)
    assert set(cards) == {"GRID", "CTRIA3", "PSHELL", "MAT1", "SPC", "FORCE"}
    for i, row in enumerate(cards["GRID"]):
        assert int(row[0]) == i+1 and row[1] == row[5] == "0"
        np.testing.assert_allclose([float(row[2]), float(row[3])], case.nodes[i], rtol=1e-9)
        assert float(row[4]) == 0
    for i, row in enumerate(cards["CTRIA3"]):
        assert row[:5] == [str(i+1), "1", *(str(n+1) for n in case.triangles[i])]
    assert cards["PSHELL"][0][3:] == [""]*5  # MID2, MID3 and coupling absent
    assert float(cards["PSHELL"][0][2]) == case.thickness_m
    assert cards["MAT1"][0][2] == ""  # G derives from E and nu
    expected = {i: set("3456") for i in range(len(case.nodes))}
    for c in case.constraints:
        expected[c.node] |= set(("1" if c.ux else "") + ("2" if c.uy else ""))
    for row in cards["SPC"]:
        assert row[0] == "1" and float(row[3]) == 0
        assert set(row[2]) == expected[int(row[1])-1]


def test_duplicate_cancelling_and_support_loads_are_preserved():
    data = rectangular_case(nx=1, ny=1, mode="tension").model_dump()
    data["loads"] = [{"node": 0, "fx_n": 10000000000000000.},
                     {"node": 0, "fx_n": 1.}, {"node": 0, "fx_n": -10000000000000000.},
                     {"node": 0, "fy_n": -23.5}, {"node": 3, "fx_n": 9.}, {"node": 3, "fx_n": -9.}]
    cards = read_cards(render_mystran_deck(AnalysisCase.model_validate(data)))
    assert len(cards["FORCE"]) == 2
    recovered = np.zeros(2)
    for row in cards["FORCE"]:
        assert row[:3] == ["2", "1", "0"]  # loads at constrained grid retained
        recovered += float(row[3])*np.array([float(row[4]), float(row[5])])
    np.testing.assert_array_equal(recovered, [1., -23.5])


@pytest.mark.parametrize("mode", ["tension", "cantilever"])
def test_serialized_model_reproduces_independent_cst_solution(mode):
    """Assemble from deck cards, not the input case; not a native solver test."""
    pytest.importorskip("solidspy")
    from anvil import solve_case
    case = rectangular_case(nx=3, ny=2, mode=mode, force_n=-237.123456789,
                            young_modulus_pa=71345678912.345, poisson_ratio=0.287654321)
    cards = read_cards(render_mystran_deck(case))
    xy = np.array([[float(v[2]), float(v[3])] for v in cards["GRID"]])
    E, nu = float(cards["MAT1"][0][1]), float(cards["MAT1"][0][3])
    t = float(cards["PSHELL"][0][2])
    D = E/(1-nu**2)*np.array([[1, nu, 0], [nu, 1, 0], [0, 0, (1-nu)/2]])
    K, F = np.zeros((2*len(xy), 2*len(xy))), np.zeros(2*len(xy))
    for row in cards["CTRIA3"]:
        tri = np.array([int(v)-1 for v in row[2:5]])
        x, y = xy[tri].T
        area2 = np.linalg.det(np.column_stack((np.ones(3), x, y)))
        b = np.array([y[1]-y[2], y[2]-y[0], y[0]-y[1]])/area2
        c = np.array([x[2]-x[1], x[0]-x[2], x[1]-x[0]])/area2
        B = np.zeros((3, 6))
        B[0, 0::2], B[1, 1::2], B[2, 0::2], B[2, 1::2] = b, c, c, b
        dofs = (2*tri[:, None] + [0, 1]).ravel()
        K[np.ix_(dofs, dofs)] += t*area2/2*(B.T @ D @ B)
    for row in cards.get("FORCE", []):
        i = 2*(int(row[1])-1)
        F[i:i+2] += float(row[3])*np.array([float(row[4]), float(row[5])])
    fixed = set()
    for row in cards["SPC"]:
        fixed.update(2*(int(row[1])-1)+int(v)-1 for v in row[2] if v in "12")
    free = sorted(set(range(len(F))) - fixed)
    u = np.zeros_like(F)
    u[free] = np.linalg.solve(K[np.ix_(free, free)], F[free])
    result = solve_case(case)
    np.testing.assert_allclose(u.reshape(-1, 2), result.displacement_m, rtol=1e-7, atol=1e-14)
    np.testing.assert_allclose((K @ u-F)[sorted(fixed)], np.array(result.reaction_n).ravel()[sorted(fixed)], rtol=1e-7, atol=1e-7)
    assert .5*u @ K @ u == pytest.approx(result.strain_energy_j, rel=1e-7)


def test_project_export_manifest_ids_and_unique_folders(tmp_path):
    project = read_mesh_project(EXAMPLES/"l-bracket-mesh-project.json")
    case = build_region_case(project)
    folder = export_mystran(case, tmp_path, mesh_project=project)
    second = export_mystran(case, tmp_path, mesh_project=project)
    assert folder != second
    assert read_case(folder/"case.json") == case
    assert read_mesh_project(folder/"mesh-project.json") == project
    deck = (folder/"model.bdf").read_bytes()
    assert b"\r" not in deck and deck == (second/"model.bdf").read_bytes()
    manifest = json.loads((folder/"manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "export_only" and manifest["native_solver_executed"] is False
    assert manifest["case_sha256"] == case_digest(case)
    assert set(manifest["files"]) == {"case.json", "model.bdf", "id-map.json", "mesh-project.json"}
    for name, digest in manifest["files"].items():
        assert hashlib.sha256((folder/name).read_bytes()).hexdigest() == digest
    mapping = json.loads((folder/"id-map.json").read_text(encoding="utf-8"))
    assert mapping["nodes"][-1] == {"anvil_node": len(case.nodes)-1, "mystran_grid": len(case.nodes)}
    assert mapping["elements"][-1]["mystran_element"] == len(case.triangles)
    assert not (folder/"result.json").exists()


def test_stale_project_rejected_before_creating_directory(tmp_path):
    project = read_mesh_project(EXAMPLES/"tension-mesh-project.json")
    case = build_region_case(project)
    case.thickness_m *= 2
    with pytest.raises(CaseError, match="do not match"):
        export_mystran(case, tmp_path/"no-output", mesh_project=project)
    assert not (tmp_path/"no-output").exists()


def test_zero_load_and_unicode_name_cannot_inject_cards(tmp_path):
    case = rectangular_case(nx=1, ny=1, force_n=0)
    case.name = "Plate — test\nINCLUDE 'bad.bdf'"
    folder = export_mystran(case, tmp_path)
    text = (folder/"model.bdf").read_text(encoding="ascii")
    assert "LOAD =" not in text and "FORCE*" not in text and "INCLUDE" not in text
    assert read_case(folder/"case.json").name == case.name
    assert json.loads((folder/"id-map.json").read_text(encoding="utf-8"))["load_set_id"] is None


def test_rejects_geometry_precision_loss_before_writing(tmp_path):
    case = rectangular_case(nx=1, ny=1, length_m=.00123456789, height_m=.00234567891)
    case.nodes = [(x+123456789.123456, y+123456789.123456) for x, y in case.nodes]
    with pytest.raises(CaseError, match="geometry"):
        export_mystran(case, tmp_path/"no-output")
    assert not (tmp_path/"no-output").exists()


def test_revalidates_mutated_input_and_detects_force_overflow(tmp_path):
    case = rectangular_case(nx=1, ny=1)
    case.nodes[0] = case.nodes[1]
    with pytest.raises(ValueError, match="Coincident"):
        export_mystran(case, tmp_path/"bad")
    data = rectangular_case(nx=1, ny=1).model_dump()
    data["loads"] = [{"node": 0, "fx_n": 1e308}]*2
    with pytest.raises(CaseError, match="overflow"):
        export_mystran(AnalysisCase.model_validate(data), tmp_path/"overflow")
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("command,filename", [("export-mystran", "tension.json"),
    ("export-mystran-project", "tension-mesh-project.json")])
def test_cli_export(command, filename, tmp_path, capsys):
    assert main([command, str(EXAMPLES/filename), "--output", str(tmp_path)]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "export_only" and not payload["native_solver_executed"]
    assert (Path(payload["export_directory"])/"model.bdf").is_file()


def test_inventory_registers_native_backend_without_probing_executable():
    from anvil.integrations import integration_inventory
    entry = next(e for e in integration_inventory() if e["name"] == "MYSTRANSolver")
    assert entry["status"] == "implemented" and not entry["available"]
    assert entry["availability_state"] == "not_probed"
