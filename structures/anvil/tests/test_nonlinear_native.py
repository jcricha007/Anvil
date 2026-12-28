"""Real native qualification and failure diagnostics, without a display."""

import json
import os
from pathlib import Path
import threading
import pytest
from anvil.solid_nonlinear import SolidNonlinearRequest, solve_nonlinear
from anvil.nonlinear_archives import read_nonlinear_run
from anvil.mystran_native import NativeCheckError

pytestmark = pytest.mark.skipif(
    not os.environ.get("ANVIL_CALCULIX_EXECUTABLE"),
    reason="Set ANVIL_CALCULIX_EXECUTABLE for real nonlinear analysis",
)
FIXTURES = Path(__file__).parent / "fixtures/nonlinear_native"


def test_native_analytical_and_increment_refinement(tmp_path):
    if os.environ.get("ANVIL_GMSH_TEST") != "1":
        pytest.skip("Set ANVIL_GMSH_TEST=1 for native Gmsh refinement")
    from anvil.nonlinear_acceptance import nonlinear_acceptance

    _, report = nonlinear_acceptance(tmp_path, require_native=True)
    assert report["passed"], report
    assert len(report["levels"]) == 3


def test_native_increment_limit_is_failed_with_diagnostics(tmp_path):
    r = SolidNonlinearRequest.model_validate_json(
        (FIXTURES / "elastic/request.json").read_text()
    )
    r.maximum_increments = 1
    with pytest.raises(NativeCheckError) as exc:
        solve_nonlinear(r, tmp_path)
    p = exc.value.directory
    report = json.loads((p / "run.json").read_text())
    assert not report["passed"] and report["status"] == "failed"
    assert report["native_solver_executed"]
    assert report["convergence_history"][0]["load_factor"] == 0.5
    assert (p / "native/model.cvg").stat().st_size > 0
    with pytest.raises(ValueError, match="completed checked"):
        read_nonlinear_run(p)


def test_native_cancel_does_not_advertise_result(tmp_path):
    r = SolidNonlinearRequest.model_validate_json(
        (FIXTURES / "plastic/request.json").read_text()
    )
    event = threading.Event()
    event.set()
    with pytest.raises(NativeCheckError) as exc:
        solve_nonlinear(r, tmp_path, cancel_event=event)
    report = json.loads((exc.value.directory / "run.json").read_text())
    assert not report["passed"] and not report["native_solver_completed"]
    assert "cancel" in report["error"].lower()


def test_native_short_workspace(tmp_path, monkeypatch):
    from anvil import solid_nonlinear

    original = solid_nonlinear.native_workspace
    monkeypatch.setattr(
        solid_nonlinear,
        "native_workspace",
        lambda archive, report: original(archive, report, short_path=True),
    )
    r = SolidNonlinearRequest.model_validate_json(
        (FIXTURES / "plastic/request.json").read_text()
    )
    p = solve_nonlinear(r, tmp_path / ("deep-model-" * 12))
    report = read_nonlinear_run(p)["report"]
    assert report["native_work_policy"] == "isolated_short_path"
    assert not Path(report["native_work_directory"]).exists()


def test_native_bending_checks_deformed_moments_and_shear(tmp_path):
    import numpy as np
    from anvil.solids import solid_preset

    r = SolidNonlinearRequest.model_validate_json(
        (FIXTURES / "elastic/request.json").read_text()
    )
    case = solid_preset(r.case.mesh, "cantilever", -100000)
    case.material.young_modulus_pa = 70e9
    p = solve_nonlinear(SolidNonlinearRequest(case=case), tmp_path)
    result = read_nonlinear_run(p)["result"]
    assert result["passed"]
    assert (
        0.004
        < np.linalg.norm(result["frames"][-1]["displacement_m"], axis=1).max()
        < 0.007
    )
    assert result["checks"]["moment_balance_relative"] < 1e-5
    assert result["checks"]["free_internal_residual_relative"] < 1e-4


def test_native_cutbacks_and_minimum_increment_failure(tmp_path):
    r = SolidNonlinearRequest.model_validate_json(
        (FIXTURES / "elastic/request.json").read_text()
    )
    # Beyond this finite-elastic compression branch's limit point: the adapter
    # must preserve cutbacks and reject the partial path, not claim a failure load.
    r.case.surface_loads[0].total_force_n = (-1e7, 0, 0)
    r.minimum_increment = 0.0001
    with pytest.raises(NativeCheckError) as exc:
        solve_nonlinear(r, tmp_path)
    report = json.loads((exc.value.directory / "run.json").read_text())
    assert not report["passed"]
    assert any(not h["converged"] for h in report["convergence_history"])
    assert max(h["attempt"] for h in report["convergence_history"]) > 1
    assert max(h["load_factor"] for h in report["convergence_history"]) < 1
    assert "increment size smaller than minimum" in report["error"]
    assert report["native_error_messages"]
