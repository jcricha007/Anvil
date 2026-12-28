"""Real-runtime acceptance. Source-format unit fixtures never satisfy these."""

import os
import pytest
from anvil.acceptance import run_acceptance


@pytest.mark.skipif(
    not (
        os.environ.get("ANVIL_MYSTRAN_EXECUTABLE")
        and os.environ.get("ANVIL_ELMER_EXECUTABLE")
    ),
    reason="Batch native acceptance requires MYSTRAN 19.0.0 and ElmerSolver 26.2",
)
def test_full_native_precice_prerequisite_batch(tmp_path):
    folder, report = run_acceptance(tmp_path, require_native=True)
    assert report["full_native_acceptance"], f"Retain diagnostics: {folder}\n{report}"
