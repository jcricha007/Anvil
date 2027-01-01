"""Installed displacement return and force coupling on a sealed synthetic wall."""
import numpy as np
import pytest

pytest.importorskip("whisper.pressure_exchange")
from anvil import fitted_feedback as feedback
from anvil.fitted_mechanics import system, expand
from anvil.fitted_report import layers
from test_whisper_guard import installation


@pytest.mark.parametrize("order", ["C3D4", "C3D10"])
def test_two_way_matches_independent_tangent(tmp_path, monkeypatch, order):
    view = installation(tmp_path, monkeypatch, order)
    wall = feedback.interface(view)
    H, n, a = wall["H"], wall["normals"], wall["area"]
    # Build an independent normal foundation on the same surface and solve once.
    slope = 2.e8
    B = (H.toarray()[:, :, None]*n[:, None, :]).reshape(len(a), -1)
    K, free = system(view)
    full = K.toarray()+slope*(B.T*a)@B
    u = expand(np.linalg.solve(full[free][:, free], view["applied"].ravel()[free]), free)
    expected = np.linalg.norm(H@u.reshape(-1, 3), axis=1).max()*1000
    result = feedback.run(view, dict(decision_limit_mm=expected*2,slope_pa_m=slope, length_mm=10., relaxation=.8, max_iterations=40), print)
    assert result["returned_peak_mm"] == pytest.approx(expected, rel=5.e-5)
    assert result["max_change_mm"] > 0.
    assert not result["returned_exceeds"] and result["decision_changed"] == result["one_way_exceeds"]
    assert not result["live_cfd"]
    assert not result["history"][0]["checks"]["passed"] and result["history"][-1]["checks"]["passed"]
    assert layers(dict(study="feedback", results=result))


def test_checkpoint_and_failure(tmp_path, monkeypatch):
    view = installation(tmp_path, monkeypatch)
    control = dict(region="modelSurface", relaxation=1., max_iterations=2,
                   force_absolute_n=1.e-12, displacement_absolute_m=1.e-14)
    restores = []
    def restore():
        restores.append(True)
    def trial(fn, **kwargs):
        return feedback.window(view, control, .01, fn, restore, **kwargs)
    with pytest.raises(ValueError, match="First participant"):
        trial(lambda x, n, u, p, i: p+100.)
    assert len(restores) == 2
    with pytest.raises(ValueError, match="finite gauge"):
        trial(lambda x, n, u, p, i: np.nan*p)
    with pytest.raises(RuntimeError, match="did not converge"):
        trial(lambda x, n, u, p, i: p*i)
    before = len(restores)
    with pytest.raises(InterruptedError):
        trial(lambda x, n, u, p, i: p, checkpoint=lambda: (_ for _ in ()).throw(InterruptedError()))
    assert len(restores) == before+1
    result = trial(lambda x, n, u, p, i: p)
    assert result["max_change_mm"] < 1.e-10
