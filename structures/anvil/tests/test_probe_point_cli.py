import json

import pytest

from anvil.cases import rectangular_case
from anvil.cli import main
from anvil.io import export_run
from anvil.service import solve_case


@pytest.fixture
def archived_plate(tmp_path, monkeypatch):
    case = rectangular_case(nx=1, ny=1, mode="tension", force_n=123)
    run = export_run(case, solve_case(case), tmp_path)
    def forbidden(*args, **kwargs):
        pytest.fail("Inspecting an archived probe must not solve")
    monkeypatch.setattr("anvil.cli.solve_case", forbidden)
    return run, case


def test_point_probe_agrees_with_element_and_uses_lowest_id_on_tie(archived_plate, capsys):
    run, case = archived_plate
    first, second = case.triangles
    shared = sorted(set(first) & set(second))
    point = [sum(case.nodes[i][axis] for i in shared) / 2 for axis in range(2)]
    assert main(["probe-run", str(run), "--point-m", *map(str, point)]) == 0
    by_point = json.loads(capsys.readouterr().out)
    assert by_point["element_id"] == 0
    assert main(["probe-run", str(run), "--element", "0"]) == 0
    assert json.loads(capsys.readouterr().out) == by_point


def test_point_probe_reports_outside_reference_mesh(archived_plate, capsys):
    run, _ = archived_plate
    assert main(["probe-run", str(run), "--point-m", "-10", "-10"]) == 2
    result = capsys.readouterr()
    assert not result.out
    assert "outside the retained mesh" in result.err


def test_point_and_explicit_id_are_mutually_exclusive(tmp_path):
    with pytest.raises(SystemExit) as exc:
        main(["probe-run", str(tmp_path), "--point-m", "0", "0", "--element", "0"])
    assert exc.value.code == 2
