"""Material provenance, load accounting and selective study identity."""
import pytest

pytest.importorskip("scipy")
from anvil import fitted_identity as ids, fitted_modes, fitted_envelopes, fitted_study
from anvil.fitted_case import Setup, read_kit, materials
from test_layer_moments import quadratic, alloy


def test_material_rebuild_and_independence(tmp_path, quadratic):
    initial = ids.identities(quadratic)
    changed = ids.rebuild(quadratic["root"], tmp_path/"out", {"A": alloy()})
    revised = ids.identities(changed)
    assert initial["mesh"] == revised["mesh"]
    assert all(initial[k] != revised[k] for k in ("stiffness", "mass", "static", "modes", "buckling"))
    assert revised["members"]["A"]["revision"] == 2
    assert revised["members"]["B"] == initial["members"]["B"]
    assert changed["report"]["parts"]["A"]["mass_kg"] == pytest.approx(.0004)
    a, b = [fitted_modes.run(v, dict(count=2), print) for v in (quadratic, changed)]
    assert a["modes"][0]["frequency_hz"] != pytest.approx(b["modes"][0]["frequency_hz"])
    assert ids.identities(fitted_study.study(quadratic["root"])) == initial
    assert ids.identities(fitted_study.study(changed["root"])) == revised
    setup = Setup.model_validate(changed["preview"]["data"]["setup"])
    setup.card_evidence["A"]["ref"]["revision"] = 5
    with pytest.raises(ValueError, match="revision"):
        materials(read_kit(changed["root"]/"kit"), setup)


def test_load_identity_and_balance(quadratic):
    initial = ids.identities(quadratic)
    r = fitted_envelopes.run(quadratic, dict(cases=[dict(name="Full"), dict(name="Half", acceleration=.5)]), print)
    for row in r["cases"]:
        assert row["balancing"] is None and row["external"] == row["mechanical"]
        assert row["closure"]["force_n"] == pytest.approx([0.]*3, abs=1e-7)
        assert row["closure"]["moment_nm"] == pytest.approx([0.]*3, abs=1e-9)
    quadratic["preview"]["data"]["setup"]["gravity"] = [0, 0, -1.]
    current = ids.identities(quadratic)
    assert current["modes"] == initial["modes"] and current["buckling"] != initial["buckling"]
    quadratic["preview"]["data"]["setup"]["fastener_n_m"] *= 2
    assert ids.identities(quadratic)["modes"] != initial["modes"]
