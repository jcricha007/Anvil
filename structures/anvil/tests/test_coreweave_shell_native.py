"""Native uniaxial section-cut verification across a two-element patch."""
import os

import numpy as np
import pytest

from anvil.airframe_shell_models import airframe_shell_case
from anvil.airframe_shell_native import solve_airframe_shell
from anvil.coreweave_resultants import checked_patch


@pytest.mark.skipif(not os.getenv("ANVIL_CALCULIX_EXECUTABLE"), reason="Needs CalculiX 2.23")
def test_checked_uniaxial_cut(tmp_path):
    from anvil.models import Material
    material = Material(name="Zero Poisson fixture", young_modulus_pa=70e9, poisson_ratio=0.)
    panel = airframe_shell_case(configuration='curved_skin', nx=1, ny=2, radius_m=0,
                               material=material, tip_force_n=(100., 0., 0.))
    run = solve_airframe_shell(panel, tmp_path, executable=os.environ["ANVIL_CALCULIX_EXECUTABLE"])
    recovered = checked_patch(run, "skin", np.eye(3).tolist())
    # Average over the length of independently integrated axial section cuts.
    force = np.sum(recovered["values"][:, :, 0]*recovered["area_weights"])/.5
    assert force == pytest.approx(100., rel=2e-4)
    assert np.max(abs(recovered["values"][:, :, 3:])) < 1e-5
