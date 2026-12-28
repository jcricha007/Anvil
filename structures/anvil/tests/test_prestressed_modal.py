import json
from pathlib import Path
from threading import Event
from unittest.mock import patch
import numpy as np
import pytest
from anvil.models import SolveError, CaseError
from anvil.prestressed_modal import (
    PrestressedModalRequest,
    render_prestressed_deck,
    solve_prestressed_modal,
    request_from_preload,
)
from anvil.prestressed_results import (
    check_preload_elasticity,
    tangent_actions,
    positive_tangent,
)
from anvil.eigen_results import UpperMatrix
from anvil.solids import GAUSS, gradients
from anvil.prestressed_acceptance import cantilever_frequency
from prestressed_test_support import extract_prestressed


def request():
    return PrestressedModalRequest.model_validate_json(
        (Path(__file__).parents[1] / "examples/prestressed-modal.json").read_text()
    )


@pytest.mark.parametrize(
    "edit",
    ["plastic", "curved", "zero_density", "too_many_modes", "pressure", "zero_force"],
)
def test_refuse_unqualified_request(edit):
    data = request().model_dump()
    if edit == "plastic":
        data["preload"]["plastic_curve"] = [
            dict(true_yield_stress_pa=1e8, equivalent_plastic_strain=x)
            for x in (0, 0.01)
        ]
    elif edit == "curved":
        node = data["preload"]["case"]["mesh"]["tetrahedra"][0][4]
        xyz = list(data["preload"]["case"]["mesh"]["nodes"][node])
        xyz[0] += 1e-8
        data["preload"]["case"]["mesh"]["nodes"][node] = xyz
    elif edit == "zero_density":
        data["density_kg_m3"] = 0
    elif edit == "too_many_modes":
        data["modes"] = 21
    elif edit == "pressure":
        data["preload"]["case"]["surface_loads"][0]["pressure_pa"] = 100
    else:
        data["preload"]["case"]["surface_loads"] = []
    with pytest.raises(ValueError):
        PrestressedModalRequest.model_validate(data)


def affine_frame(r, f):
    x = np.asarray(r.case.mesh.nodes)
    e, nu = r.case.material.young_modulus_pa, r.case.material.poisson_ratio
    strain = (f.T @ f - np.eye(3)) / 2
    pk2 = (
        e * nu / ((1 + nu) * (1 - 2 * nu)) * np.trace(strain) * np.eye(3)
        + e / (1 + nu) * strain
    )
    sigma = f @ pk2 @ f.T / np.linalg.det(f)
    row = sigma[[0, 1, 2, 0, 1, 2], [0, 1, 2, 1, 2, 0]]
    return dict(
        displacement_m=x @ (f - np.eye(3)).T,
        ip_stress_pa=np.tile(row, (len(r.case.mesh.tetrahedra), 4, 1)),
    )


def test_affine_constitutive_and_strain_envelope():
    r = request()
    frame = affine_frame(r, np.array([[1.002, 0.001, 0], [0, 0.999, 0], [0, 0, 1.001]]))
    assert check_preload_elasticity(r, frame)["constitutive_stress_relative"] < 1e-10
    frame["ip_stress_pa"] *= 1.01
    with pytest.raises(SolveError, match="constitutive"):
        check_preload_elasticity(r, frame)
    with pytest.raises(SolveError, match="1%"):
        check_preload_elasticity(r, affine_frame(r, np.diag([1.02, 1, 1])))


def test_tangent_is_derivative_of_internal_force():
    r = request()
    frame = affine_frame(r, np.array([[1.002, 0.003, 0], [0, 1, 0.001], [0, 0, 0.999]]))
    x = np.asarray(r.case.mesh.nodes)
    v = np.random.default_rng(29).normal(size=x.shape)
    e, nu = r.case.material.young_modulus_pa, r.case.material.poisson_ratio

    def force(u):
        out = np.zeros_like(u)
        for row in np.asarray(r.case.mesh.tetrahedra):
            for q in GAUSS:
                _, g, jac = gradients(x[row], q)
                f = np.eye(3) + u[row].T @ g
                strain = (f.T @ f - np.eye(3)) / 2
                pk2 = (
                    e * nu / ((1 + nu) * (1 - 2 * nu)) * np.trace(strain) * np.eye(3)
                    + e / (1 + nu) * strain
                )
                np.add.at(out, row, jac / 24 * (g @ (f @ pk2).T))
        return out

    h = 1e-8
    difference = (
        force(frame["displacement_m"] + h * v) - force(frame["displacement_m"] - h * v)
    ) / (2 * h)
    action = tangent_actions(r, frame, v[:, :, None])[:, :, 0]
    np.testing.assert_allclose(action, difference, rtol=2e-6, atol=0.1)


def test_indefinite_matrix_is_refused_even_with_positive_diagonal(tmp_path):
    pytest.importorskip("scipy")
    p = tmp_path / "matrix"
    p.write_text("1 1 1\n1 2 2\n2 2 1\n")
    with pytest.raises(SolveError, match="positive definite"):
        positive_tangent(UpperMatrix(p, 2))
    p.write_text("1 1 2\n1 2 1\n2 2 2\n")
    assert positive_tangent(UpperMatrix(p, 2)) == pytest.approx(0.75)


def test_beam_characteristic_unloaded_limit_and_signed_load():
    pytest.importorskip("scipy")
    e, rho, length, area, inertia = 70e9, 2700, 0.5, 0.0006, 2e-8
    reference = (
        1.875104068711961**2
        / (2 * np.pi * length**2)
        * np.sqrt(e * inertia / (rho * area))
    )
    f = lambda force: cantilever_frequency(e, rho, length, area, inertia, force)
    assert f(0) == pytest.approx(reference, rel=1e-10)
    assert f(-4000) < f(0) < f(4000)
    with pytest.raises(ValueError, match="buckling"):
        f(-2 * np.pi**2 * e * inertia / (4 * length**2))


def test_two_stage_decks_keep_loads_in_static_step_only():
    r = request()
    for matrices in (False, True):
        deck = render_prestressed_deck(r, matrices=matrices)
        static, eigen = deck.split("*STEP, PERTURBATION")
        assert "*STEP, NLGEOM" in static and "*CLOAD" in static
        assert "*CLOAD" not in eigen and "*DENSITY" in static
        assert (
            "SOLVER=MATRIXSTORAGE" in eigen if matrices else "*FREQUENCY\n4\n" in eigen
        )


def test_cancelled_job_and_stale_source_never_start_native(tmp_path):
    r = request()
    event = Event()
    event.set()
    with patch("anvil.prestressed_modal.calculix_executable") as binary:
        with pytest.raises(CaseError, match="cancelled"):
            solve_prestressed_modal(r, tmp_path / "out", cancel_event=event)
        binary.assert_not_called()
    folder = extract_prestressed(tmp_path)
    report = json.loads((folder / "run.json").read_text())
    source = folder / report["preload_directory"]
    bound = request_from_preload(source, density_kg_m3=2700, modes=4)
    with (source / "run.json").open("a") as stream:
        stream.write("\n")
    with patch("anvil.prestressed_modal.calculix_executable") as binary:
        with pytest.raises(CaseError, match="changed since selection"):
            solve_prestressed_modal(bound, tmp_path / "out", preload_directory=source)
        binary.assert_not_called()
    assert not (tmp_path / "out").exists()


def test_dead_force_deck_allows_only_integration_roundoff():
    from anvil.solid_nonlinear import matches_dead_force_deck

    r = request()
    expected = render_prestressed_deck(r).encode("ascii")
    lines = expected.decode("ascii").splitlines(keepends=True)
    first = lines.index("*CLOAD\n") + 1
    end = next(i for i in range(first, len(lines)) if lines[i].startswith("*"))

    def scaled(factor):
        changed = lines.copy()
        for i in range(first, end):
            node, dof, value = changed[i].split(",")
            changed[i] = f"{node},{dof},{float(value) * factor:.17g}\n"
        return "".join(changed).encode("ascii")

    assert matches_dead_force_deck(r.case, expected, scaled(1 + 1e-13))
    assert not matches_dead_force_deck(r.case, expected, scaled(1.001))
    assert not matches_dead_force_deck(
        r.case, expected, expected.replace(b"*STEP, PERTURBATION", b"*STEP")
    )
    duplicate = "".join(lines[:end] + [lines[first]] + lines[end:]).encode("ascii")
    assert not matches_dead_force_deck(r.case, expected, duplicate)
    invalid = lines.copy()
    node, dof, _ = invalid[first].split(",")
    invalid[first] = f"{node},{dof},nan\n"
    assert not matches_dead_force_deck(
        r.case, expected, "".join(invalid).encode("ascii")
    )
