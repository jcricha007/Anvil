import os
import pytest


def test_fresh_prestressed_references(tmp_path):
    binary = os.environ.get("ANVIL_CALCULIX_EXECUTABLE")
    if not binary or os.environ.get("ANVIL_GMSH_TEST") != "1":
        pytest.skip(
            "Set ANVIL_CALCULIX_EXECUTABLE and ANVIL_GMSH_TEST=1 for fresh prestressed qualification"
        )
    pytest.importorskip("scipy")
    pytest.importorskip("gmsh")
    from anvil.prestressed_acceptance import prestressed_acceptance

    _, report = prestressed_acceptance(tmp_path, executable=binary)
    assert report["passed"], report
