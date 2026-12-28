"""Real Gmsh + CalculiX execution; never substituted by format fixtures."""

import os
import pytest
from anvil.solid_studies import solid_acceptance


@pytest.mark.skipif(
    not os.environ.get("ANVIL_CALCULIX_EXECUTABLE"),
    reason="Native 3D acceptance requires CalculiX 2.23 and the solids extra",
)
def test_calculix_tension_pressure_and_cantilever_refinement(tmp_path, monkeypatch):
    # Exercise the Windows execution policy on every platform, with a deliberately
    # deep archive root. Native execution stays short while review remains portable.
    from anvil import calculix, solid_meshing

    original = calculix._native_workspace
    monkeypatch.setattr(
        calculix,
        "_native_workspace",
        lambda archive, report: original(archive, report, short_path=True),
    )
    original_mesh = solid_meshing._mesh_workspace
    monkeypatch.setattr(
        solid_meshing,
        "_mesh_workspace",
        lambda archive, report: original_mesh(archive, report, short_path=True),
    )
    output = tmp_path / ("nested-archive-" + "x" * 60)
    folder, report = solid_acceptance(output, require_native=True)
    assert report["full_native_acceptance"], f"Retain diagnostics: {folder}\n{report}"
