import json
from pathlib import Path
from queue import Queue
from unittest.mock import patch
import pytest
from anvil.cli import main
from anvil.solid_jobs import solid_worker
from anvil.structural_projects import StructuralProject
from structural_project_test_support import extract_project

EXAMPLE = Path(__file__).parents[1] / "examples/structural-project.json"


def test_schema_and_export_only(tmp_path, capsys):
    assert main(["schema", "structural-project"]) == 0
    assert "StructuralLoadCase" in capsys.readouterr().out
    assert (
        main(["export-structural-inputs", str(EXAMPLE), "--output", str(tmp_path)]) == 0
    )
    output = json.loads(capsys.readouterr().out)
    assert output["status"] == "export_only" and not output["native_solver_executed"]
    assert len(list(Path(output["directory"]).glob("*.inp"))) == 6
    assert main(["inspect-structural-project", output["directory"]]) == 2


def test_inspect_and_worker_binding(tmp_path, capsys):
    pytest.importorskip("pyccx")
    root = extract_project(tmp_path)
    assert main(["inspect-structural-project", str(root)]) == 0
    assert json.loads(capsys.readouterr().out)["passed"]
    p = StructuralProject.model_validate_json(EXAMPLE.read_text())
    q = Queue()
    with patch(
        "anvil.structural_project_runs.run_structural_project", return_value=root
    ) as run:
        solid_worker(q, "structural-project", p, tmp_path, {"executable": "chosen"})
        _, path, loaded, error = q.get_nowait()
        assert path == root and error is None and loaded["project"] == p
        run.assert_called_once_with(p, tmp_path, executable="chosen")
        changed = p.model_copy(update=dict(name="different submission"))
        solid_worker(q, "structural-project", changed, tmp_path, {})
        assert "submitted request" in str(q.get_nowait()[-1])
