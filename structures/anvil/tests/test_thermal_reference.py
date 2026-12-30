"""Independent slab comparisons and identification of the exact mesh handed to Elmer."""
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

import numpy as np
import pytest

pytest.importorskip("scipy")
from anvil import fitted_thermal_check as check
from anvil import fitted_thermal_reference as reference


def test_film_series_and_radiation():
    x = np.array([0., .005, .01])
    for t in (.25, 1., 10.):
        field = reference.transient(x, t)
        assert 300. < field[0] < field[1] < field[2] < 330.
        # Differentiate the smooth extension with a five-point stencil at both boundaries.
        eps = 1.e-5
        delta = (reference.transient(x-2*eps, t)-8*reference.transient(x-eps, t)
                 +8*reference.transient(x+eps, t)-reference.transient(x+2*eps, t))/(12*eps)
        assert 20*delta[0] == pytest.approx(2000*(field[0]-300.), rel=1.e-6)
        assert 20*delta[2] == pytest.approx(2000*(330.-field[2]), rel=1.e-6)
    with pytest.raises(ValueError):
        reference.transient(x, 0.)
    result = reference.benchmarks()
    for name, row in result.items():
        assert row["radiation_max_error_k"] < 1.e-6
        spatial = [r["spatial_error_k"] for r in row["fixed_32_steps"]]
        assert spatial[0] > spatial[1] > spatial[2] > 0.
        temporal = [r["temporal_error_k"] for r in row["transient_one_second"]]
        assert all(1.7 < a/b < 2.2 for a, b in zip(temporal, temporal[1:]))
        assert row["fixed_32_steps"][-1]["max_error_k"] < (.15 if name == "C3D4" else .05)


@pytest.mark.skipif(os.getenv("ANVIL_GMSH_TEST") != "1", reason="requires Gmsh 4.15.2")
def test_prepared_deck_and_solver_dispatch(tmp_path, monkeypatch):
    from anvil import thermal_solid_native as native
    from anvil.io import case_digest
    info = check.export_elmer(tmp_path)
    root, pin = Path(info["directory"]), info["case_sha256"]
    assert case_digest(reference.prepared(root, pin)) == pin
    with pytest.raises(ValueError, match="identity"):
        reference.prepared(root, "a"*64)

    def stop(case, runs, *, executable):
        assert case_digest(case) == pin and executable == Path("solver")
        raise InterruptedError("before solver")
    monkeypatch.setattr(native, "solve_thermal_solid", stop)
    monkeypatch.setattr(sys, "argv", ["film", "--prepared", str(root), "--case-sha256", pin,
                                     "--elmer", "solver", "--runs", str(tmp_path/"artifacts")])
    with pytest.raises(InterruptedError, match="before solver"):
        check.main()
    extra = root/"extra"
    extra.write_bytes(b"x")
    with pytest.raises(ValueError, match="inventory"):
        check.main()
    extra.unlink()
    deck = root/"native"/"case.sif"
    deck.write_bytes(deck.read_bytes().replace(b"Real 330", b"Real 350"))
    run = json.loads((root/"run.json").read_bytes())
    run["files"]["native/case.sif"] = sha256(deck.read_bytes()).hexdigest()
    (root/"run.json").write_text(json.dumps(run), encoding="utf-8")
    with pytest.raises(ValueError, match="differs"):
        check.main()
