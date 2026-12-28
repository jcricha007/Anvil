import os
import pytest


@pytest.mark.skipif(
    not os.environ.get("ANVIL_CALCULIX_EXECUTABLE")
    or os.environ.get("ANVIL_GMSH_TEST") != "1",
    reason="Set ANVIL_CALCULIX_EXECUTABLE and ANVIL_GMSH_TEST=1 for fresh modal qualification",
)
def test_fresh_participation_clusters_and_density_scaling(tmp_path):
    from anvil.modal_acceptance import modal_acceptance

    path, report = modal_acceptance(tmp_path, require_native=True)
    assert report["passed"], report
    assert len(report["studies"]) == 2
    assert report["studies"][1]["checks"]["cluster_tracking_exercised"]
