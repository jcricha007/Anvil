"""Opt-in fresh Gmsh/CalculiX assembly physics and cancellation checks."""

import json
import os
from threading import Event
import numpy as np
import pytest
from anvil.assembly_acceptance import assembly_acceptance
from anvil.assembly_archives import read_assembly_run
from anvil.assembly_meshing import BondedBarRequest, run_bonded_bar, mesh_bonded_bar
from anvil.assemblies import solve_assembly
from anvil.mystran_native import NativeCheckError
from anvil.models import CaseError

pytestmark = pytest.mark.skipif(
    not os.environ.get("ANVIL_CALCULIX_EXECUTABLE") or os.environ.get("ANVIL_GMSH_TEST") != "1",
    reason="Set ANVIL_CALCULIX_EXECUTABLE and ANVIL_GMSH_TEST=1 for native bonded assemblies")


@pytest.fixture(scope="module")
def qualified(tmp_path_factory):
    folder, report = assembly_acceptance(tmp_path_factory.mktemp("assemblies-native"))
    assert report["passed"], report
    return folder, report


def test_fresh_analytical_limits_and_cantilever_force_moment(qualified):
    folder, report = qualified
    assert report["refinement_passed"]
    assert report["benchmarks"][1]["elements"] > report["benchmarks"][0]["elements"]
    assert all(r["passed"] for r in report["benchmarks"])
    loaded = read_assembly_run(folder / report["benchmarks"][-1]["directory"])
    r = loaded["result"]
    np.testing.assert_allclose(r["bonds"][0]["force_on_a_n"], [0, 0, -100], atol=.02)
    moment = np.cross(np.array([.1, .01, .01])-r["moment_origin_m"], [0, 0, -100])
    np.testing.assert_allclose(r["bonds"][0]["moment_on_a_nm"], moment, atol=.002)


def test_three_body_chain(tmp_path):
    request = BondedBarRequest(segments=[dict(name=name, length_m=length,
        material=dict(young_modulus_pa=modulus, poisson_ratio=0))
        for name, length, modulus in [("left", .03, 70e9), ("middle", .025, 210e9), ("right", .045, 100e9)]],
        width_m=.02, height_m=.02, mesh_size_m=.015, force_n=500)
    path = run_bonded_bar(request, tmp_path)
    loaded = read_assembly_run(path)
    c, r = loaded["case"], loaded["result"]
    reference = 500/.02**2 * sum(s.length_m/s.material.young_modulus_pa for s in request.segments)
    np.testing.assert_allclose(np.asarray(r["displacement_m"])[c.mesh.region_nodes("xmax"), 0], reference, rtol=1e-5)
    for bond in r["bonds"]:
        np.testing.assert_allclose(bond["force_on_a_n"], [500, 0, 0], atol=.01)
    np.testing.assert_allclose(r["bodies"][1]["interface_force_n"], 0, atol=.01)


@pytest.mark.parametrize("stage", ["mesh", "solve"])
def test_precancelled_job_retains_nonreviewable_diagnostics(qualified, tmp_path, stage):
    folder, report = qualified
    loaded = read_assembly_run(folder / report["benchmarks"][0]["directory"])
    cancel = Event()
    cancel.set()
    with pytest.raises(NativeCheckError) as failure:
        if stage == "mesh":
            mesh_bonded_bar(BondedBarRequest.model_validate(loaded["case"].mesh.provenance["recipe"]), tmp_path, cancel_event=cancel)
        else:
            solve_assembly(loaded["case"], tmp_path, cancel_event=cancel)
    path = failure.value.directory
    assert "cancel" in str(failure.value).lower()
    assert not json.loads((path / "run.json").read_text())["passed"]
    with pytest.raises(CaseError):
        read_assembly_run(path)
