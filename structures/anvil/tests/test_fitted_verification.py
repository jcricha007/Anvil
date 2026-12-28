"""Verification is separate from physical validation of the installation."""
import copy
import json
import os

import numpy as np
import pytest

pytest.importorskip("scipy")
from anvil import fitted_crosscheck, fitted_sensitivity, fitted_study, fitted_verification as verify
from anvil.fitted_benchmark import benchmark
from anvil.fitted_worker import execute
from test_fitted_assembly import fixture, mesh


@pytest.fixture
def solved(tmp_path, monkeypatch):
    kit = tmp_path/"kit"
    setup = fixture(kit)
    monkeypatch.setattr(fitted_study, "generate", mesh)
    folder, pin = fitted_study.prepare(kit, setup, tmp_path/"cases")
    return fitted_study.study(folder, solve_pin=pin, include_operators=True)


def test_prism_exact_extension_and_convergence_in_bending():
    axial = benchmark(2, False)
    assert axial["end_m"] == pytest.approx(8.e-6, rel=1.e-9)
    assert axial["displacement_relative_l2"] < 1.e-9
    a, b, c = [benchmark(n) for n in (1, 2, 4)]
    assert c["exact_end_m"] == pytest.approx(-64.e-6)
    assert c["displacement_relative_l2"] < b["displacement_relative_l2"] < a["displacement_relative_l2"]
    assert c["energy_relative_error"] < .18 < b["energy_relative_error"] < a["energy_relative_error"]


def test_equilateral_and_reversed_jacobian():
    p = np.array([[[0., 0., 0.], [1., 0., 0.], [.5, np.sqrt(.75), 0.],
                   [.5, np.sqrt(3)/6, np.sqrt(2./3)]]])
    assert verify.mean_ratio(p)[0] == pytest.approx(1.)
    with pytest.raises(ValueError, match="Jacobian"):
        verify.mean_ratio(p[:, [1, 0, 2, 3]])


@pytest.mark.parametrize("other", [[0, 1, 2, 3], [0, 1, 2, 4], [0, 1, 4, 5], [0, 4, 5, 6]])
def test_non_solid_contacts_rejected(other):
    with pytest.raises(ValueError):
        verify.topology(np.array([[0, 1, 2, 3], other]))


def test_three_way_face():
    with pytest.raises(ValueError, match="two neighbours"):
        verify.topology(np.array([[0, 1, 2, 3], [1, 0, 2, 4], [0, 1, 2, 5]]))


def test_energy_cg_and_geometry(solved):
    row = verify.inspect(solved)
    assert row["mesh_mass_kg"] == pytest.approx(row["cad_mass_kg"])
    assert row["mesh_cg_m"] == pytest.approx([.0025, .0025, 0.])
    assert row["relative_energy_error"] < 1.e-8
    assert row["connector_energy_j"] > 0
    assert row["members"]["A"]["boundary_only_volume_fraction"] == 1
    assert row["max_part_force_residual_n"] < 1.e-9
    solved["stress"] = solved["stress"]+1.e5
    with pytest.raises(ValueError, match="recovery mismatch"):
        verify.inspect(solved)


def test_wrong_spring_energy_and_absent_probe(solved):
    row = verify.inspect(solved, dict(A=[.3, 0., 0.], B=[0., 0., 0.]))
    assert row["members"]["A"]["probe_displacement_m"] is None
    assert row["members"]["B"]["probe_displacement_m"] == [0., 0., 0.]
    solved["operators"][2][:] *= 2.
    with pytest.raises(ValueError, match="Energy"):
        verify.inspect(solved)


def test_successive_tracks_hotspot_and_identity(solved):
    first = verify.inspect(solved)
    second = dict(first, cells=5, size_mm=7., peak_part="other", peak_centre_m=[0., .02, 0.])
    diff = verify.successive(first, second)
    assert diff["peak_changed_part"] and diff["peak_shift_m"] > .01
    assert diff["non_increasing_parts"] == ["A", "B"]
    for replacement in (dict(case_sha256="other"), dict(cells=1), dict(size_mm=14.)):
        with pytest.raises(ValueError):
            verify.successive(first, dict(second, **replacement))


def test_bore_zones_use_volume_weights_and_report_empty():
    zones = [("near", np.zeros(3), .006), ("far", np.ones(3), .006)]
    v = verify._zone_data(zones, np.zeros((2, 3)), np.array([1., 3.]), np.array([2., 4.]))
    assert v["near"]["rms_pa"] == pytest.approx(np.sqrt(13.))
    assert v["far"]["cells"] == 0 and "peak_pa" not in v["far"]


def test_identical_replay_and_stale_review(solved, tmp_path):
    receipt = dict(mode="verify", directory=str(solved["root"]), pin=solved["preview"]["sha256"])
    result = execute(receipt, lambda *_: None)
    assert result["verification"] == verify.inspect(solved)
    with pytest.raises(ValueError, match="changed"):
        execute(dict(receipt, report="0"*64), lambda *_: None)
    with pytest.raises(ValueError, match="original"):
        execute(dict(receipt, pin="0"*64), lambda *_: None)
    with pytest.raises(ValueError):
        verify.series([solved["root"]]*2)
    pytest.importorskip("gmsh")
    out = tmp_path/"evidence.json"
    argv = [str(solved["root"]), "--output", str(out)]
    verify.main(argv)
    assert json.loads(out.read_bytes())["studies"] == [result["verification"]]
    with pytest.raises(SystemExit):
        verify.main(argv)


def test_halving_bond_does_not_change_original_solution(solved):
    with pytest.raises(ValueError, match="original pressure"):
        fitted_sensitivity.pressure_trial(solved, solved["root"])
    before = copy.deepcopy(solved["preview"])
    result = fitted_sensitivity.inspect(solved)
    assert list(result["trials"]) == ["bond_modulus_pa"]
    assert result["trials"]["bond_modulus_pa"]["strain_energy_j"] > result["baseline"]["strain_energy_j"]
    assert solved["preview"] == before


def test_solver_output_rejects_bad_order_or_unexpected_increment(tmp_path):
    path = tmp_path/"verify.dat"
    header = "displacements (vx,vy,vz) for set MEMBERS\n\n"
    stress = "stresses (elem, integ.pnt.,sxx,syy,szz,sxy,sxz,syz) for set SOLIDS\n\n1 1 0 0 0 1 0 0\n"
    path.write_text(header+"1 0 1 0\n"+stress)
    u, vm = fitted_crosscheck._read_dat(path, 1, 1)
    assert u.shape == (1, 3) and vm[0] == pytest.approx(np.sqrt(3.))
    for row in ("2 0 1 0", "1 inf 0 0", "1 0 0"):
        path.write_text(header+row+"\n"+stress)
        with pytest.raises(ValueError):
            fitted_crosscheck._read_dat(path, 1, 1)
    path.write_text(header+"1 0 1 0\n"+stress+header)
    with pytest.raises(ValueError):
        fitted_crosscheck._read_dat(path, 1, 1)


@pytest.mark.skipif(not os.environ.get("ANVIL_CALCULIX_EXECUTABLE"), reason="CalculiX 2.23 unavailable")
def test_full_assembly_comparison_in_calculix(solved):
    result = fitted_crosscheck.run(solved)
    for field in ("displacement_m", "von_mises_pa"):
        assert result[field]["relative_l2"] < 1.e-5


@pytest.mark.skipif(not os.environ.get("ANVIL_CALCULIX_EXECUTABLE"), reason="CalculiX 2.23 unavailable")
def test_quadratic_bending_reference():
    pytest.importorskip("pyccx")
    from anvil.fitted_benchmark import quadratic_reference
    r = quadratic_reference()
    assert r["cells"] == 48 and r["end_m"] == pytest.approx(-.000064)
    assert r["displacement_relative_l2"] < 1.e-5


def test_reference_sites_preserve_a_physical_location(solved):
    from anvil.fitted_links import joints
    from anvil.fitted_case import read_kit, Setup

    kit = read_kit(solved["root"]/"kit")
    kit["contacts"] = []
    setup = Setup.model_validate(dict(solved["preview"]["data"]["setup"],
        seats=[dict(a="A", b="B", total_n_m=1.e6, search_mm=5.)]))
    points = np.array([[.002, .001, 0.], [.001, .002, 0.], [.002, .003, 0.]])
    args = solved["x"], solved["preview"]["data"]["bodies"], kit, setup
    H, k, _, _ = joints(*args, reference_sites={("A", "B"): points})
    np.testing.assert_allclose(H[:, :4]@solved["x"][:4], points, atol=1.e-12)
    np.testing.assert_allclose(H@solved["x"], np.zeros_like(points), atol=1.e-12)
    assert k.sum() == pytest.approx(1.e6)
    with pytest.raises(ValueError, match="Invalid reference"):
        joints(*args, reference_sites={("A", "B"): points[:2]})
    with pytest.raises(ValueError, match="supplemental"):
        verify.series([solved["root"]], fixed_seats=True)


def test_history_respects_origin_and_reference(tmp_path):
    from anvil.fitted_resultants import compare_history
    from anvil.fitted_case import digest

    target = tmp_path/"pressure"
    inputs, output = target/"source"/"inputs", target/"source"/"native_case"
    inputs.mkdir(parents=True)
    output.mkdir()
    packet = dict(points_m=[[0., 0., 0.], [1., 0., 0.], [0., 1., 0.]], triangles=[[0, 1, 2]],
                  marker="wing", absolute_pressure_pa=[106., 106., 106.], reference_pressure_pa=100.)
    (target/"pressure.json").write_text(json.dumps(packet))
    cfg = ("SOLVER= EULER\nREF_DIMENSIONALIZATION= DIMENSIONAL\nMARKER_MONITORING= ( wing )\n"
           "FREESTREAM_PRESSURE= 100\nREF_LENGTH= 2\nREF_ORIGIN_MOMENT_X= 1\n"
           "REF_ORIGIN_MOMENT_Y= 0\nREF_ORIGIN_MOMENT_Z= 0\n")
    path = inputs/"case.cfg"
    path.write_text(cfg)
    (output/"history.csv").write_text("CFx,CFy,CFz,CMx,CMy,CMz,RefForce\n0,0,-1.5,-.25,-.5,0,2\n")
    audit = [dict(packet_sha256=digest(packet))]
    result = compare_history(tmp_path, audit)
    assert result["force_difference_n"] == result["moment_difference_nm"] == 0.
    for changed in (cfg.replace("wing", "tail"), cfg.replace("= 100", "= 99"), "bad"):
        path.write_text(changed)
        assert "unavailable" in compare_history(tmp_path, audit)
    (target/"pressure.json").write_text("{}")
    with pytest.raises(ValueError, match="changed"):
        compare_history(tmp_path, audit)
