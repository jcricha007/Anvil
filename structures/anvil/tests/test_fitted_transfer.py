"""Independent mechanics checks for distributed joints and local wall probes."""
import numpy as np
import pytest

pytest.importorskip("scipy")
from scipy import sparse

from anvil.fitted_bearing import Bolt, BearingSystem
from anvil.fitted_benchmark import _prism
from anvil.fitted_case import SkinProbe
from anvil.fitted_links import adhesive_sites
from anvil.fitted_skin import trace, sufficient, verify, refine
from anvil.fitted_verification import refinement_step


def fixture():
    n = 24
    angle = np.arange(n)*2*np.pi/n
    x, faces, bores = [], {}, []
    for side, z in (("a", 0.), ("b", .003)):
        ids = np.arange(n)+len(x)
        for height in (z, z+.003):
            x.extend(np.stack((.001*np.cos(angle), .001*np.sin(angle), np.full(n, height)), axis=1))
        nxt = np.roll(ids, -1)
        faces[side] = np.vstack((np.array([ids, ids+n, nxt+n]).T, np.array([ids, nxt+n, nxt]).T))
        bores.append(dict(joint="ab", index="1", part=side, hole_mm=2., x_mm=0., y_mm=0., z_mm=z*1000,
                          end_x_mm=0., end_y_mm=0., end_z_mm=z*1000+3))
    row = dict(id="ab", a="a", contact_body="b")
    hole = dict(index="1", hole_mm=2., x_mm=0., y_mm=0., z_mm=3., nx=0., ny=0., nz=1.)
    return np.array(x), dict(bores=bores), row, hole, faces


def bolt_case():
    x, kit, row, h, faces = fixture()
    return x, Bolt(x, kit, row, h, faces.__getitem__, 1.e7)


def test_bore_reproduces_rigid_translation_tilt_and_free_spin():
    x, bolt = bolt_case()
    motion = np.cross([.08, -.03, .1], x)+[.002, .001, .01]
    _, f = bolt.response(motion)
    assert np.max(abs(f)) < 1.e-9
    # Equal and opposite axial displacements across two identical sides.
    u = np.zeros_like(x)
    u[:len(x)//2, 2] = 1.e-5
    members, slip = bolt.report(u)
    assert members["a"]["axial_n"] == pytest.approx(-100.)
    assert members["b"]["axial_n"] == pytest.approx(100.)
    assert slip == pytest.approx(.5e-5)
    assert members["a"]["peak_radial_traction_pa"] < 1.e-5


def test_bearing_energy_equilibrium_and_augmented_system(monkeypatch):
    monkeypatch.delenv("ANVIL_MKL_RT", raising=False)
    x, bolt = bolt_case()
    u = np.random.default_rng(42).normal(size=x.shape)*1.e-5
    slip, f = bolt.response(u)
    assert f.sum(axis=0) == pytest.approx(np.zeros(3), abs=1.e-10)
    assert np.cross(x[bolt.nodes], f).sum(axis=0) == pytest.approx(np.zeros(3), abs=1.e-10)
    assert np.sum(f*u[bolt.nodes]) == pytest.approx(np.sum(f*slip))
    base = sparse.eye(u.size, format="csr")*1.e5
    system = BearingSystem(base, [bolt])
    top = system.upper()
    full = (top+top.T-sparse.diags(top.diagonal())).toarray()
    n = u.size
    condensed = full[:n, :n]-full[:n, n:]@np.linalg.solve(full[n:, n:], full[n:, :n])
    assert condensed@u.ravel() == pytest.approx(system@u.ravel())
    recovered = system.solve((condensed@u.ravel()).reshape(-1, 3), np.array([], dtype=int))
    assert recovered == pytest.approx(u)


@pytest.mark.parametrize("problem", ["missing", "wrong_diameter", "incomplete", "reversed", "wrong_axis"])
def test_bore_rejects_inconsistent_drill_or_incomplete_mesh(problem):
    x, kit, row, hole, faces = fixture()
    if problem == "missing":
        kit["bores"].pop()
    if problem == "wrong_diameter":
        kit["bores"][0]["hole_mm"] = 3.
    if problem == "incomplete":
        faces["a"] = faces["a"][:12]
    if problem == "reversed":
        faces["a"] = faces["a"][:, ::-1]
    if problem == "wrong_axis":
        hole["nx"] = .1
    with pytest.raises(ValueError):
        Bolt(x, kit, row, hole, faces.__getitem__, 10.)


def test_bond_excludes_hole_and_requires_recorded_samples():
    hole = dict(joint="ab", x_mm=0., y_mm=0., z_mm=1., hole_mm=2., nx=0., ny=0., nz=1.)
    samples = [[0., 0., .001, .5], [.003, 0., .001, .5]]
    kit = dict(patches={"ab": samples}, holes=[hole])
    row = dict(id="ab")
    assert len(adhesive_sites(kit, row, False)) == 2
    with pytest.raises(ValueError, match="Re-export"):
        adhesive_sites(kit, row, True)
    kit["bond_patches"] = kit["patches"]
    result = adhesive_sites(kit, row, True)
    assert result.shape == (1, 4) and result[0, 0] == .003


def probe():
    return SkinProbe(part="skin", start_mm=(25.3, 1.12, 8.), end_mm=(25.3, 1.12, -8.),
                     radius_mm=9., intervals=4)


def test_probe_checks_longest_material_crossing_and_replay():
    p = probe()
    x, t, _ = _prism(1)
    old = trace(1000*x, t, p)
    assert old["wall_path_mm"] == pytest.approx(10.) and not sufficient(old)
    nodes, cells, _ = _prism(5)
    def rebuild(field):
        assert field[1:] == (9., 2.5, "skin")
        return nodes*1000, cells
    new_x, new_t = refine(1000*x, t, p, rebuild, 10., lambda *_: None)
    assert sufficient(trace(new_x, new_t, p))
    bodies = [dict(name="skin", role="skin", start=0, end=len(x), first=0, stop=len(t))]
    with pytest.raises(ValueError, match="probe"):
        verify(x, t, bodies, p)
    row = dict(size_mm=14., skin_probe=p.model_dump())
    assert refinement_step(dict(size_mm=14.), row) == "skin"
    with pytest.raises(ValueError):
        refinement_step(row, dict(row, skin_probe=dict(row["skin_probe"], radius_mm=7.)))


@pytest.mark.parametrize("end", [(25.3, 1.12, 8.), (25.3, 1.12, 0.), (45., 1.12, -8.)])
def test_probe_cannot_stop_inside_or_skim_a_wall(end):
    x, t, _ = _prism(2)
    with pytest.raises(ValueError):
        trace(1000*x, t, probe().model_copy(update=dict(end_mm=end)))


def test_bond_sampling_reuses_on_face_points_and_preserves_weight():
    from anvil.fitted_sensitivity import coarsen

    samples = [[float(i), -1., 3., 1. + i % 7] for i in range(521)]
    trial = coarsen(samples)
    assert len(trial) == 256
    assert sum(p[3] for p in trial) == pytest.approx(sum(p[3] for p in samples))
    sites = {tuple(p[:3]) for p in samples}
    assert all(tuple(p[:3]) in sites and p[3] > 0 for p in trial)
    assert coarsen(trial) == trial
