import csv
import hashlib
import json
from pathlib import Path

import pytest

from anvil import CaseError, solve_case
from anvil.cases import rectangular_case
from anvil.cli import main
from anvil.io import export_run, read_case


@pytest.fixture
def solved():
    pytest.importorskip("solidspy")
    case = rectangular_case(mode="tension", nx=2, ny=2)
    return case, solve_case(case)


def test_export_round_trip_hashes_and_unique_folders(tmp_path, solved):
    case, result = solved
    folder = export_run(case, result, tmp_path)
    another = export_run(case, result, tmp_path)
    assert folder != another
    assert read_case(folder/"case.json") == case
    assert json.loads((folder/"result.json").read_text(encoding="utf-8"))["case_sha256"] == result.case_sha256
    manifest = json.loads((folder/"manifest.json").read_text(encoding="utf-8"))
    for name, expected in manifest["files"].items():
        assert hashlib.sha256((folder/name).read_bytes()).hexdigest() == expected
    with (folder/"nodes.csv").open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == len(case.nodes)
    assert float(rows[-1]["ux_m"]) == result.displacement_m[-1][0]
    with (folder/"elements.csv").open(encoding="utf-8", newline="") as stream:
        assert len(list(csv.DictReader(stream))) == len(case.triangles)


def test_export_rejects_stale_results(tmp_path, solved):
    case, result = solved
    case.name = "Edited case"
    with pytest.raises(CaseError, match="different case"):
        export_run(case, result, tmp_path)
    assert not list(tmp_path.iterdir())


def test_cli_demo_validate_solve(tmp_path, capsys):
    pytest.importorskip("solidspy")
    path = tmp_path/"demo.json"
    assert main(["demo", str(path), "--mode", "tension"]) == 0
    assert main(["demo", str(path)]) == 2
    assert main(["validate", str(path)]) == 0
    assert main(["solve", str(path), "--output", str(tmp_path/"runs")]) == 0
    assert len(list((tmp_path/"runs").glob("*/result.json"))) == 1
    assert main(["solve", str(path), "--backend", "unknown"]) == 2
    assert main(["validate", str(tmp_path/"missing.json")]) == 2
    path.write_text('{"units": "bad"}', encoding="utf-8")
    assert main(["validate", str(path)]) == 2
    assert "ANVIL:" in capsys.readouterr().err


def test_cli_schema_and_inventory(capsys):
    assert main(["schema"]) == 0
    assert json.loads(capsys.readouterr().out)["title"] == "AnalysisCase"
    assert main(["integrations", "--json"]) == 0
    entries = json.loads(capsys.readouterr().out)
    assert len(entries) == 29
    by_name = {entry["name"]: entry for entry in entries}
    assert len(by_name) == len(entries)
    for name in ("FEniCSx", "KratosMultiphysics"):
        assert by_name[name]["status"] == "partial"
        assert by_name[name]["availability_state"] == "external_runtime_not_probed"
        assert by_name[name]["available"] is False


@pytest.mark.parametrize("field", ["Mesh", "Displacement", "Von Mises stress"])
def test_result_plot_renders_headlessly(tmp_path, solved, field):
    pytest.importorskip("matplotlib")
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    from anvil.plotting import draw_case
    case, result = solved
    figure = Figure()
    FigureCanvasAgg(figure)
    draw_case(figure, case)
    draw_case(figure, case, result, field=field, deformation_scale=20)
    image = tmp_path/f"{field.replace(' ', '-')}.png"
    figure.savefig(image)
    assert image.stat().st_size > 5000
