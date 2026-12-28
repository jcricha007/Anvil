import os
import pytest


def test_fresh_native_structural_qualification(tmp_path):
    if (
        not os.environ.get("ANVIL_CALCULIX_EXECUTABLE")
        or os.environ.get("ANVIL_GMSH_TEST") != "1"
    ):
        pytest.skip(
            "Set ANVIL_CALCULIX_EXECUTABLE and ANVIL_GMSH_TEST=1 for fresh structural qualification"
        )
    from anvil.structural_project_acceptance import structural_project_acceptance

    _, report = structural_project_acceptance(tmp_path)
    assert report["status"] == "benchmarks_passed", report
    assert report["passed"]
