"""Independent equilibrium, material and connection controls on a four-part fixture."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

pytest.importorskip("scipy")
pytest.importorskip("gmsh")
from anvil import wing_fixture, wing_reference as ref
from anvil.fitted_case import read_kit
from anvil.fitted_links import joints


@pytest.fixture(scope="module")
def baseline(tmp_path_factory):
    path = tmp_path_factory.mktemp("root")/"kit"
    return path, wing_fixture.kit(path)


@pytest.mark.parametrize("order", ["C3D4", "C3D10"])
@pytest.mark.parametrize("case", ["shear", "couple"])
def test_reference(case, order, baseline, tmp_path):
    kit, pin = baseline
    view = ref.solve(kit, tmp_path, ref.reference(pin, case, order, 1))
    data = ref.replay(view["root"])
    assert data["energy_j"] > 0
    assert data["measured_support"]["moment_nm"][0] == pytest.approx(-.013 if case == "shear" else -.01)
    assert data["measured_support"]["force_n"][2] == pytest.approx(-1 if case == "shear" else 0, abs=1e-7)
    assert set(data["members"]) == set(wing_fixture.BLOCKS)
    if case == "shear" and order == "C3D4":
        env = dict(os.environ, PYTHONPATH=str(Path(ref.__file__).parents[1]))
        subprocess.run([sys.executable, "-m", "anvil.wing_reference", str(view["root"]), "--replay"],
                       env=env, cwd=tmp_path, check=True, timeout=180)
    report = view["report"]
    report["applied"]["moment_nm"] = [0, .013, 0]
    with pytest.raises(ValueError, match="axes"):
        ref.balance(report, case)
    data["materials"]["Skin"]["E_GPa"] = 77.
    (view["root"]/"reference.json").write_text(json.dumps(data))
    with pytest.raises(ValueError, match="identity"):
        ref.replay(view["root"])
    (view["root"]/"kit"/"part-Skin.step").write_bytes(b"edited")
    with pytest.raises(ValueError, match="changed"):
        ref.replay(view["root"])


def test_rib_needs_a_path(baseline):
    from anvil.fitted_case import Setup
    folder, pin = baseline
    kit = read_kit(folder)
    x, cells, bodies = wing_fixture.mesh(folder, kit["parts"], 2., print)
    kit["contacts"] = [r for r in kit["contacts"] if r["a"] != "Rib"]
    with pytest.raises(ValueError, match="route to a support.*Rib"):
        joints(x, bodies, kit, Setup.model_validate(ref.reference(pin, "shear", "C3D4", 1)), cells=cells)


def test_repeated_geometry_identity(baseline, tmp_path):
    assert wing_fixture.kit(tmp_path/"kit") == baseline[1]


def test_independent_step_remesh(baseline, tmp_path):
    pytest.importorskip("OCP")
    from anvil.fitted_study import prepare
    folder, pin = baseline
    path, preview = prepare(folder, ref.reference(pin, "shear", "C3D4", 1), tmp_path)
    ref.balance(ref.study(path, solve_pin=preview)["report"], "shear")
