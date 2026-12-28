"""Production order elevation, local targeting, solution and replay contracts."""
import os

import numpy as np
import pytest

pytest.importorskip("scipy")
from anvil import fitted_crosscheck, fitted_study as study, fitted_verification as verify
from anvil.fitted_benchmark import benchmark
from anvil.fitted_case import Refinement, Setup
from anvil.fitted_elasticity import body_forces
from anvil.fitted_mesh import regions
from anvil.fitted_pressure import boundary, transfer
from anvil.fitted_quadratic import elevate, upgrade, validate
from anvil.fitted_worker import execute
from anvil.helix_connections import Card
from test_fitted_assembly import CARD, TET, fixture, mesh
from test_fitted_flight import X, CELLS, BODIES, surface


def test_shared_midpoints_and_faces_are_owned_per_member():
    x, t = elevate(np.vstack((TET, -TET[-1])), np.array([[0, 1, 2, 3], [0, 2, 1, 4]]))
    assert len(x) == 14 and len(set(t[0]) & set(t[1])) == 6
    validate(x, t, 5)
    assert verify.topology(t)[:2] == (6, 14)
    assert boundary(t).shape == (6, 6)
    switched = t.copy()
    switched[0, [4, 6]] = t[0, [6, 4]]
    with pytest.raises(ValueError, match="midside"):
        validate(x, switched, 5)
    x[-1, 1] += 1.e-8
    with pytest.raises(ValueError, match="midside"):
        validate(x, t, 5)
    x, t, bodies = upgrade(*mesh())
    assert len(x) == 20 and t[0].max() < bodies[1]["start"] <= t[1].min()


@pytest.mark.parametrize("bending", [False, True])
def test_quadratic_prism_reproduces_polynomial_fields(bending, monkeypatch):
    monkeypatch.delenv("ANVIL_MKL_RT", raising=False)
    result = benchmark(1, bending, quadratic=True)
    assert result["end_m"] == pytest.approx(-64.e-6 if bending else 8.e-6, rel=1.e-9)
    assert result["displacement_relative_l2"] < 1.e-9
    assert result["energy_relative_error"] < 1.e-9


def test_consistent_weight_and_mass_moment(tmp_path):
    x, t, bodies = upgrade(*mesh())
    cfg = fixture(tmp_path/"kit")
    loads, masses = body_forces(x, t, bodies, {n: Card(**CARD) for n in ("A", "B")}, cfg)
    resultant = np.array(cfg.gravity)*masses["A"]
    assert loads[0] == pytest.approx(-.05*resultant)
    assert loads[4] == pytest.approx(.2*resultant)
    assert loads[:10].sum(axis=0) == pytest.approx(resultant)
    assert np.cross(x[:10], loads[:10]).sum(axis=0) == pytest.approx(np.cross(TET.mean(axis=0), resultant))


def test_uniform_face_traction_goes_to_midsides_and_preserves_work():
    x, t, bodies = upgrade(X, CELLS, BODIES)
    packet = dict(surface(), points_m=X[[0, 2, 1]].tolist(), absolute_pressure_pa=[100100.]*3)
    f, audit = transfer(packet, x, t, bodies)
    expected = np.zeros_like(x)
    expected[t[0, 4:7], 2] = .5/3
    assert f == pytest.approx(expected, abs=1.e-13)
    assert audit["coverage"]["Wing.Skin"]["points"] == 7
    f, audit = transfer(surface(), x, t, bodies)
    assert f.sum(axis=0) == pytest.approx([0., 0., .16])
    assert max(audit["relative_errors"].values()) < 1.e-12


def test_refinement_follows_real_contact_and_bore_segments():
    kit = dict(parts=[dict(name=n, role="skin") for n in ("A", "B", "C")],
               contacts=[dict(kind="Wing root", a="A", contact_body="B", id="joint")],
               patches={"joint": [[.02, -.01, .005, .01]]},
               bores=[dict(part="B", x_mm=20., y_mm=-10., z_mm=5.,
                           end_x_mm=20., end_y_mm=-10., end_z_mm=14.)])
    local = regions(kit, Refinement(root_mm=5., bore_mm=.8))
    assert set(local) == {"A", "B"}
    assert local["A"][0][0] == pytest.approx([20., -10., 5.])
    assert local["A"][0][1:] == (10., 5., "root")
    assert local["B"][-1][0] == pytest.approx([20., -10., 14.])
    assert local["B"][-1][1:] == (4., .8, "bore")
    assert regions(kit, None) == {}
    with pytest.raises(ValueError, match="No drilled"):
        regions(dict(kit, bores=[]), Refinement(bore_mm=.8))
    with pytest.raises(ValueError, match="No installed"):
        regions(dict(kit, contacts=[]), Refinement(root_mm=6.))


@pytest.mark.parametrize("local", [{}, {"root_mm": 0.}, {"bore_mm": 5.},
                                    {"root_mm": 14., "root_radius_mm": 20.}, {"bore_mm": float("nan")}])
def test_reject_invalid_targets(tmp_path, local):
    with pytest.raises(ValueError):
        Setup.model_validate(dict(fixture(tmp_path/"kit").model_dump(), refinement=local))


@pytest.fixture
def pair(tmp_path, monkeypatch):
    root = tmp_path/"kit"
    cfg = fixture(root)
    monkeypatch.setattr(study, "generate", mesh)
    cases = []
    for kind in ("C3D4", "C3D10"):
        path, pin = study.prepare(root, dict(cfg.model_dump(), element_type=kind), tmp_path/"cases")
        study.study(path, solve_pin=pin)
        cases.append(study.study(path, include_operators=True))
    return cases


def test_replay_order_check_and_locked_evidence(pair):
    a, b = pair
    assert b["preview"]["data"]["kind"] == "anvil-installed-v2"
    row = verify.inspect(b)
    assert row["nodes"] == 20 and row["relative_energy_error"] < 1.e-8
    assert row["relative_stress_error"] < 1.e-8
    receipt = execute(dict(mode="compare", directory=str(b["root"]), other=str(a["root"])), progress=lambda _: None)
    assert receipt["comparison"]["change"]["step"] == "order"
    with pytest.raises(ValueError, match="identical parent"):
        verify.successive(verify.inspect(a), dict(row, parent_sha256="e"*64))
    with pytest.raises(ValueError, match="identical loading"):
        verify.successive(verify.inspect(a), dict(row, case_sha256="f"*64))
    path = b["root"]/"cells.npy"
    t = np.load(path)
    t[0, 4] = t[0, 5]
    np.save(path, t)
    with pytest.raises(ValueError):
        study.study(b["root"])


def test_compare_accepts_only_monotone_local_refinement():
    left = dict(size_mm=14., element_type="C3D10", refinement=Refinement(root_mm=6., bore_mm=1.2).model_dump())
    right = dict(left, refinement=Refinement(root_mm=4., bore_mm=.8).model_dump())
    assert verify.refinement_step(left, right) == "local"
    for candidate in (dict(right, size_mm=10.), dict(right, element_type="C3D4"),
                      dict(right, refinement=dict(right["refinement"], bore_mm=1.6)),
                      dict(right, refinement=dict(right["refinement"], root_radius_mm=20.))):
        with pytest.raises(ValueError):
            verify.refinement_step(left, candidate)


@pytest.mark.skipif(not os.environ.get("ANVIL_CALCULIX_EXECUTABLE"), reason="CalculiX 2.23 unavailable")
def test_full_quadratic_stress_and_displacement_against_ccx(pair):
    result = fitted_crosscheck.run(pair[1])
    for field in ("displacement_m", "von_mises_pa"):
        assert result[field]["relative_l2"] < 1.e-5


def test_gauss_output_requires_all_four_points_in_order(tmp_path):
    dat = tmp_path/"verify.dat"
    text = ("displacements (vx,vy,vz) for set MEMBERS\n\n1 1 2 3\n"
            "sxx,syy,szz,sxy,sxz,syz) for set SOLIDS\n\n")
    for ids in ([1, 2, 3, 4], [1, 2, 4, 4], [1, 2, 3]):
        dat.write_text(text+"".join(f"1 {i} {i} 0 0 0 0 0\n" for i in ids))
        if ids == [1, 2, 3, 4]:
            _, vm = fitted_crosscheck._read_dat(dat, 1, 1, 4)
            assert vm.tolist() == [4.]
        else:
            with pytest.raises(ValueError):
                fitted_crosscheck._read_dat(dat, 1, 1, 4)


def test_local_mesh_density_on_a_real_step_volume(tmp_path):
    gmsh = pytest.importorskip("gmsh")
    pytest.importorskip("OCP")
    from anvil.fitted_mesh import generate
    gmsh.initialize([], readConfigFiles=False, interruptible=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("volume")
        gmsh.model.occ.addBox(0., 0., 0., 40., 20., 10.)
        gmsh.model.occ.synchronize()
        gmsh.write(str(tmp_path/"part-A.step"))
    finally:
        gmsh.finalize()
    parts = [dict(name="A", role="skin", parent="Wing", volume_mm3=8000., centroid_mm=[20., 10., 5.])]
    centre = np.array([0., 10., 5.])
    x, t, _ = generate(tmp_path, parts, 6.)
    y, u, _ = generate(tmp_path, parts, 6., local={"A": [(centre, 6., 1.2, "root")]})
    assert len(u) > len(t)
    def counts(nodes, focus):
        return int(np.sum(np.linalg.norm(nodes*1000-focus, axis=1) <= 6.))

    assert counts(y, centre) > 3*counts(x, centre)
    assert counts(y, centre) > 3*counts(y, [40., 10., 5.])


def test_quadratic_large_mesh_requires_explicit_backend(monkeypatch):
    from anvil.fitted_quadratic import QuadraticSystem
    monkeypatch.delenv("ANVIL_MKL_RT", raising=False)
    x = np.zeros((260001, 3))
    matrix = QuadraticSystem(x, None, [], {}, None, None)
    with pytest.raises(ValueError, match="ANVIL_MKL_RT"):
        matrix.solve(x, np.array([0]))


def test_native_backend_rejects_bad_inputs_before_loading():
    from scipy.sparse import csr_matrix
    from anvil.fitted_direct import solve_upper
    with pytest.raises(ValueError, match="upper triangle"):
        solve_upper(csr_matrix([[1., 1.], [1., 2.]]), np.ones(2), "relative")
    with pytest.raises(ValueError, match="absolute"):
        solve_upper(csr_matrix([[1., 1.], [0., 2.]]), np.ones(2), "relative")


@pytest.mark.skipif(not os.environ.get("ANVIL_MKL_RT"), reason="oneMKL unavailable")
def test_native_quadratic_bending():
    assert benchmark(1, quadratic=True)["displacement_relative_l2"] < 1.e-9
