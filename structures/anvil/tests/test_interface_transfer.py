"""Independent geometry, rigid motion, adjoint work and admission regressions."""

import copy
import hashlib
import json

import numpy as np
import pytest

from anvil.interface_transfer import (
    InterfaceSurface, InterfaceTransferOptions, build_interface_transfer,
    read_interface_transfer, validate_interface_transfer_record, write_interface_transfer,
)
from anvil.models import CaseError


def surface(n, *, curved=True, lo=-0.5, hi=0.5, rotation=None, shift=None):
    points = []
    for y in np.linspace(lo, hi, n):
        for x in np.linspace(lo, hi, n):
            points.append((x, y, 0.2 * x * x + 0.1 * y * y if curved else 0.0))
    points = np.asarray(points)
    if rotation is not None:
        points = points @ rotation.T
    if shift is not None:
        points += shift
    triangles = []
    for j in range(n - 1):
        for i in range(n - 1):
            a = j * n + i
            triangles.extend(((a, a + 1, a + n + 1), (a, a + n + 1, a + n)))
    return InterfaceSurface(node_ids=[100 + 7 * i for i in range(len(points))],
                            points_m=points.tolist(), triangles=triangles, patch_name="skin")


def options(n):
    step = 1.0 / (n - 1)
    return InterfaceTransferOptions(max_distance_m=step, support_radius_m=3.5 * step,
                                    max_surface_gap_m=0.1 * step, max_neighbors=32)


def test_coincident_node_permutation_and_opposite_domain_normals(tmp_path):
    s = surface(5)
    order = np.random.default_rng(8).permutation(len(s.points_m))
    inverse = np.argsort(order)
    f = s.model_copy(deep=True)
    f.points_m = np.asarray(s.points_m)[order].tolist()
    f.node_ids = [999 + i for i in range(len(order))]
    f.triangles = [tuple(int(i) for i in inverse[[a, c, b]]) for a, b, c in s.triangles]
    f.normal_orientation = "outward_fluid"
    transfer = build_interface_transfer(s, f)
    displacements = np.random.default_rng(2).normal(size=(len(order), 3))
    force = np.random.default_rng(4).normal(size=(len(order), 3))
    np.testing.assert_array_equal(transfer.displacements(displacements), displacements[order])
    np.testing.assert_array_equal(transfer.forces(force), force[inverse])
    assert transfer.proof["nnz"] == len(order)
    assert transfer.audit(displacements, force)["passed"]
    path = tmp_path / "interface.json"
    write_interface_transfer(path, transfer)
    assert read_interface_transfer(path).to_record() == transfer.to_record()
    with pytest.raises(FileExistsError):
        write_interface_transfer(path, transfer)
    # Public data cannot mutate the admitted operator.
    transfer.matrix.data[:] = 0
    transfer.structure.points_m[0] = (99, 99, 99)
    transfer.proof["physical_qualification"] = True
    np.testing.assert_array_equal(transfer.displacements(displacements), displacements[order])
    assert transfer.proof["physical_qualification"] is False


@pytest.mark.parametrize("curved", [False, True])
def test_nonmatching_rotated_patch_affine_rigid_motion_and_conservation(curved):
    axis = np.array([1, 2, 3.0]) / np.sqrt(14)
    skew = np.array([[0, -axis[2], axis[1]], [axis[2], 0, -axis[0]], [-axis[1], axis[0], 0]])
    angle = 0.74
    rotation = np.eye(3) + np.sin(angle) * skew + (1 - np.cos(angle)) * skew @ skew
    shift = np.array([3.1, -2.7, 1.4])
    s = surface(9, curved=curved, rotation=rotation, shift=shift)
    f = surface(12, curved=curved, lo=-0.43, hi=0.43, rotation=rotation, shift=shift)
    transfer = build_interface_transfer(s, f, options(9))
    xs, xf = np.array(s.points_m), np.array(f.points_m)
    gradient = np.array([[0.01, 0.03, -0.002], [-0.02, 0.001, 0.04], [0.017, -0.004, -0.007]])
    offset = np.array([0.03, -0.07, 0.04])
    np.testing.assert_allclose(transfer.displacements(xs @ gradient.T + offset),
                               xf @ gradient.T + offset, rtol=0, atol=2e-13)
    omega = np.array([0.002, -0.003, 0.004])
    rigid_s, rigid_f = np.cross(omega, xs) + offset, np.cross(omega, xf) + offset
    np.testing.assert_allclose(transfer.displacements(rigid_s), rigid_f, rtol=0, atol=2e-13)
    rng = np.random.default_rng(174)
    force = rng.normal(size=xf.shape) * 25
    displacement = rng.normal(size=xs.shape) * 0.001
    structural_force = transfer.forces(force)
    fluid_displacement = transfer.displacements(displacement)
    # Compute independent observables without using operator.audit or its proof.
    np.testing.assert_allclose(structural_force.sum(axis=0), force.sum(axis=0), atol=2e-11)
    np.testing.assert_allclose(np.cross(xs, structural_force).sum(axis=0),
                               np.cross(xf, force).sum(axis=0), atol=2e-10)
    assert abs(np.vdot(displacement, structural_force) - np.vdot(fluid_displacement, force)) < 2e-12
    audit = transfer.audit(displacement, force)
    assert audit["passed"] and not audit["physical_qualification"]
    assert audit["deformed_moment_error_nm"] < 2e-10
    assert transfer.proof["nnz"] <= 32 * len(xf)
    assert max(row["weight_l1"] for row in transfer.proof["rows"]) <= 2
    assert any(not row["coincident"] for row in transfer.proof["rows"])


def test_curved_non_affine_field_improves_under_source_refinement():
    # Independent smooth analytic field, deliberately outside the affine basis.
    f = surface(18, lo=-0.39, hi=0.39)
    xf = np.asarray(f.points_m)
    def analytic(points):
        x, y, z = points.T
        return np.column_stack((np.sin(2 * x) * np.cos(y), x * y, np.exp(y) + z * z))
    errors = []
    for n in (9, 17, 33):
        s = surface(n)
        transfer = build_interface_transfer(s, f, options(n))
        error = transfer.displacements(analytic(np.asarray(s.points_m))) - analytic(xf)
        errors.append(float(np.sqrt(np.mean(error * error))))
    assert errors[1] < 0.45 * errors[0]
    assert errors[2] < 0.45 * errors[1]
    assert errors[2] < 0.001


def test_planar_off_plane_admission_does_not_fake_affine_reproduction():
    s = surface(5, curved=False)
    f = surface(4, curved=False, lo=-0.3, hi=0.3, shift=np.array([0, 0, 1e-4]))
    with pytest.raises(CaseError, match="outside the affine support"):
        build_interface_transfer(s, f, options(5))


@pytest.mark.parametrize("change,match", [
    (lambda f: setattr(f, "frame", "unknown_frame"), "frames"),
    (lambda f: setattr(f, "patch_name", "different_skin"), "patch_name"),
    (lambda f: setattr(f, "normal_orientation", "outward_fluid"), "normals disagree"),
    (lambda f: setattr(f, "triangles", [f.triangles[0][::-1], *f.triangles[1:]]), "consistently oriented"),
    (lambda f: setattr(f, "triangles", [*f.triangles, f.triangles[0]]), "Duplicate"),
])
def test_bad_scope_orientation_or_connectivity_rejected(change, match):
    s, f = surface(5), surface(5)
    change(f)
    with pytest.raises(CaseError, match=match):
        build_interface_transfer(s, f)


def test_disconnected_interfaces_do_not_bridge_nearby_sheets():
    s = surface(3)
    bad = s.model_dump()
    bad["points_m"] += [(x, y, z + 0.01) for x, y, z in s.points_m]
    bad["node_ids"] += [i + 1000 for i in s.node_ids]
    bad["triangles"] += [(a + 9, b + 9, c + 9) for a, b, c in s.triangles]
    with pytest.raises(CaseError, match="Disconnected"):
        build_interface_transfer(bad, bad)


def test_pinched_vertex_does_not_join_distinct_sheets():
    pinched = InterfaceSurface(node_ids=[0, 1, 2, 3, 4], patch_name="pinched",
        points_m=[(0, 0, 0), (1, 0, 0), (0, 1, 0), (-1, 0, 0), (0, -1, 0)],
        triangles=[(0, 1, 2), (0, 3, 4)])
    with pytest.raises(CaseError, match="vertex fan"):
        build_interface_transfer(pinched, pinched)


def test_nearby_connected_banks_do_not_transfer_across_a_gap():
    # Two coplanar banks share normals and connect only at their distant end.
    # Euclidean nearest-neighbor support alone would mix both banks.
    x = [-0.22, -0.12, -0.02, 0.02, 0.12, 0.22]
    y = [-0.2, -0.1, 0.0, 0.1, 0.2, 0.3]
    points = [(a, b, 0.0) for b in y for a in x]
    triangles = []
    for j in range(5):
        for i in range(5):
            if i == 2 and j < 4:
                continue
            a = j * 6 + i
            triangles += [(a, a + 1, a + 7), (a, a + 7, a + 6)]
    s = InterfaceSurface(node_ids=list(range(36)), points_m=points,
                         triangles=triangles, patch_name="skin")
    f = surface(4, curved=False, lo=-0.04, hi=0.04, shift=np.array([-0.07, 0, 0]))
    opts = InterfaceTransferOptions(max_distance_m=0.12, support_radius_m=0.18)
    transfer = build_interface_transfer(s, f, opts)
    field = np.repeat((np.asarray(points)[:, 0] > 0)[:, None], 3, axis=1)
    np.testing.assert_array_equal(transfer.displacements(field), np.zeros((16, 3)))


def test_evidence_reader_rejects_duplicate_json_and_linked_paths(tmp_path, monkeypatch):
    import anvil.interface_transfer as module
    path = tmp_path / "duplicate.json"
    path.write_text('{"kind":"interface_transfer","kind":"interface_transfer"}', encoding="utf-8")
    with pytest.raises(CaseError, match="duplicate JSON key"):
        read_interface_transfer(path)
    original = module.Path.lstat
    class LinkStat:
        st_mode = 0o120777
        st_file_attributes = 0
    monkeypatch.setattr(module.Path, "lstat", lambda self: LinkStat() if self == path else original(self))
    with pytest.raises(CaseError, match="Linked"):
        read_interface_transfer(path)


def test_nonmatching_requires_explicit_distance_and_gap_bounds():
    s, f = surface(5), surface(4, lo=-0.3, hi=0.3)
    with pytest.raises(CaseError, match="max_distance_m"):
        build_interface_transfer(s, f)
    with pytest.raises(CaseError, match="max_surface_gap_m"):
        build_interface_transfer(s, f, options(5).model_copy(update={"max_surface_gap_m": 0}))
    with pytest.raises(CaseError, match="conditioning"):
        build_interface_transfer(s, f, options(5).model_copy(update={"max_condition_number": 1.01}))


def test_extrapolation_is_bounded_even_when_rank_and_distance_pass():
    s = surface(5, curved=False)
    f = surface(3, curved=False, lo=0.55, hi=0.65)
    opts = InterfaceTransferOptions(max_distance_m=1, support_radius_m=2, max_surface_gap_m=0.3,
                                    max_weight_l1=1.1)
    with pytest.raises(CaseError, match="extrapolation"):
        build_interface_transfer(s, f, opts)


def test_rehashed_altered_operator_is_rejected_by_reconstruction():
    record = build_interface_transfer(surface(5), surface(5)).to_record()
    changed = copy.deepcopy(record)
    changed["operator"]["data"][0] = 0.5
    def digest(item):
        return hashlib.sha256(json.dumps(item, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()
    changed["proof"]["operator_sha256"] = digest(changed["operator"])
    changed["record_sha256"] = digest({k: v for k, v in changed.items() if k != "record_sha256"})
    with pytest.raises(CaseError, match="reconstruction"):
        validate_interface_transfer_record(changed)


def test_bad_field_shapes_and_nonfinite_values_fail():
    transfer = build_interface_transfer(surface(3), surface(3))
    with pytest.raises(CaseError, match="node_ids order"):
        transfer.displacements(np.zeros((3, 3)))
    with pytest.raises(CaseError, match="finite"):
        transfer.forces(np.full((9, 3), np.nan))
