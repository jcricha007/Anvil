import json
from pathlib import Path
from unittest.mock import patch

from anvil.cli import main

EXAMPLE = Path(__file__).parents[1] / "examples" / "structural-project.json"


def test_describe_can_show_named_selection_uses_without_solving(capsys):
    with patch("anvil.structural_project_cli.run_structural_project", side_effect=AssertionError):
        args = ["describe-structural-request", str(EXAMPLE)]
        assert main([*args, "--include-selections"]) == 0
        details = json.loads(capsys.readouterr().out)
        assert main(args) == 0
        plain = json.loads(capsys.readouterr().out)
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    rows = details.pop("selections")
    assert details == plain
    assert [row["name"] for row in rows] == sorted(data["selections"])
    assert any(row["boundary_cases"] for row in rows)
    assert any(row["load_cases"] for row in rows)
    for row in rows:
        selection = data["selections"][row["name"]]
        assert row["entry_count"] == len(selection[row["kind"]])
        assert row["entry_count"] > 0
        assert "nodes" not in row and "faces" not in row
