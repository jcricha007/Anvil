from types import SimpleNamespace

from anvil.engineering_evidence import summarize


def test_anvil_single_solve_does_not_claim_mesh_independence_or_validation():
    result = SimpleNamespace(backend="solidspy", backend_version="1", free_residual_relative=1e-12,
        force_balance_relative=2e-12, moment_balance_relative=3e-12)
    rows = summarize(result)
    assert rows[0][1] == "RECORDED"
    assert rows[2][1] == "MISSING"
    assert rows[3][1] == "UNKNOWN"


def test_anvil_study_reports_stop_reason_as_evidence_not_error_bound():
    study = SimpleNamespace(report=SimpleNamespace(levels=[1, 2, 3], stop_reason="tolerance_met"))
    row = summarize(None, study)[2]
    assert row[1] == "RECORDED"
    assert "not an error bound" in row[2]
