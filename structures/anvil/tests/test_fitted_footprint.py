"""Conservative root transfer and local peak diagnostics."""
import numpy as np
import pytest

pytest.importorskip("scipy")
from scipy.spatial import cKDTree
from anvil.fitted_footprint import root_samples, transfer
from anvil.fitted_links import joints
from anvil.fitted_case import read_kit
from test_shared_mounts import fixture, settings, mesh


def test_clip_by_represented_area_and_exclude_bores_in_pairs():
    p = np.array([[.01, 0., 0., .0001], [.02, 0., 0., .0004]])
    bore = dict(nx=0, ny=1, nz=0, x_mm=13., y_mm=0., z_mm=0., hole_mm=3.)
    pts, avg, info = root_samples(p, .0005, 8., [bore])
    assert info["min_radius_mm"] == pytest.approx(np.sqrt(100/np.pi))
    assert info["max_radius_mm"] == 8. and info["excluded_pairs"] > 0
    assert np.all(np.linalg.norm(pts[:, [0, 2]]-[.013, 0.], axis=1) > .0015)
    np.testing.assert_allclose(avg@pts, p[:, :3], atol=1.e-13)
    with pytest.raises(ValueError, match="overlap"):
        root_samples(p, .0005, 8., [dict(bore, hole_mm=50.)])


def test_distributed_interpolation_preserves_rigid_motion_wrench_and_work():
    x = np.indices((9, 3, 9)).reshape(3, -1).T*.002
    patch = np.array([[.008, .002, .008, .0002]])
    pts, avg, info = root_samples(patch, .0002, 6., [])
    H = transfer(x, np.arange(len(x)), pts, avg, .012, cKDTree(x), patch[:, :3])
    assert H.nnz > 8
    rigid = lambda xyz: np.array([1., 3., 4.])+np.cross([3., 4., 5.], xyz)
    np.testing.assert_allclose(H@rigid(x), rigid(patch[:, :3]), atol=1.e-12)
    f = np.array([[20., -5., 1.]])
    nodes = H.T@f
    np.testing.assert_allclose(nodes.sum(axis=0), f[0], atol=1.e-11)
    np.testing.assert_allclose(np.cross(x, nodes).sum(axis=0), np.cross(patch[0, :3], f[0]), atol=1.e-12)
    u = np.random.default_rng(418).normal(size=x.shape)
    assert ((H@u)*f).sum() == pytest.approx((u*nodes).sum())


def test_only_on_eligible_roots(tmp_path):
    cfg = settings(fixture(tmp_path/"kit"), interfaces=dict(root_spread_mm=1.))
    kit = read_kit(tmp_path/"kit")
    x, t, bodies = mesh()
    with pytest.raises(ValueError, match="wing-root"):
        joints(x, bodies, kit, cfg, cells=t)
    joint = kit["contacts"][0]
    joint.update(kind="Wing root", gap_axis="other")
    with pytest.raises(ValueError, match="Span Y"):
        joints(x, bodies, kit, cfg, cells=t)
    joint.update(gap_axis="Span Y")
    H, k, groups, _ = joints(x, bodies, kit, cfg, cells=t)
    assert groups[0]["footprint"]["limit_mm"] == 1.
    assert sum(k) == pytest.approx(cfg.bond_modulus_pa*50*.001/.1)
    np.testing.assert_allclose(H@x, 0., atol=1.e-11)
    with pytest.raises(ValueError):
        settings(cfg, interfaces=dict(root_spread_mm=0))


def test_peak_nodal_loads_are_kept_separate():
    from anvil.fitted_footprint import peak_loads
    from scipy.sparse import csr_matrix
    x = np.eye(3)
    groups = [dict(label=str(i), a="skin", b="rib", kind="adhesive", first=i, count=1) for i in range(2)]
    view = dict(u=x, operators=(None, csr_matrix([[1., 0., -1.], [0., 1., -1.]]), np.array([1., 4.])),
                applied=x*3., preview=dict(data=dict(audit=dict(connectors=groups))))
    loads = peak_loads(view, "skin", [0, 1])
    assert loads["applied_norm_n"] == pytest.approx(np.sqrt(18.))
    assert [c["joint"] for c in loads["connections"]] == ["1", "0"]
    assert loads["connections"][0]["norm_n"] == pytest.approx(4*np.sqrt(2.))
