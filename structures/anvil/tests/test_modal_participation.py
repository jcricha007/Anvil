import copy
import hashlib
import json
from pathlib import Path
import shutil
import numpy as np
import pytest
from anvil.eigen_archives import (
    read_eigen_run,
    export_eigen_csv,
    export_eigen_vtu,
    eigen_grid,
)
from anvil.modal_participation import participation_values, modal_matrix
from anvil.models import CaseError

FIXTURE = Path(__file__).parent / "fixtures/eigen_native/modal"


class DenseMetric:
    def __init__(self, values):
        self.values = np.asarray(values)

    def dot(self, values):
        return self.values @ values


def test_native_tables_and_distinct_mass_denominators():
    loaded = read_eigen_run(FIXTURE)
    p = loaded["participation"]
    assert p["passed"]
    assert p["physical_mesh_mass_kg"] == pytest.approx(0.0972)
    np.testing.assert_allclose(p["reference_mass_kg"], 0.09248514, rtol=1e-7)
    assert p["modes"][0]["effective_mass_kg"][2] == pytest.approx(0.05940910, rel=1e-6)
    assert p["modes"][-1]["cumulative_mass_fraction"][2] == pytest.approx(
        0.6423646, rel=1e-6
    )
    assert max(p["checks"].values()) < p["tolerance"]
    assert read_eigen_run(FIXTURE.parent / "buckling")["participation"] is None


def test_complete_basis_captures_reference_and_sign_scale_invariance():
    matrix = DenseMetric([[2.0, 1.0], [1.0, 2.0]])
    x = np.array([[1.0, 1.0], [1.0, -1.0]])
    directions = np.eye(2)
    original = participation_values(x, matrix, directions)
    changed = participation_values(x * [-13, 0.02], matrix, directions)
    np.testing.assert_allclose(original["cumulative"][-1], 1)
    np.testing.assert_allclose(changed["effective"], original["effective"])
    np.testing.assert_allclose(
        changed["participation"], original["participation"] * [[-1], [1]]
    )
    np.testing.assert_allclose(
        original["normalized"].T @ matrix.values @ original["normalized"],
        np.eye(2),
        atol=1e-15,
    )
    # Consistent-mass off-diagonal terms matter; a diagonal-only calculation differs.
    assert not np.allclose(
        original["effective"],
        participation_values(x, DenseMetric(np.diag([2.0, 2.0])), directions)[
            "effective"
        ],
    )


@pytest.mark.parametrize(
    "vectors", [np.zeros((2, 2)), np.ones((2, 2)), np.full((2, 2), np.nan)]
)
def test_invalid_basis_rejected(vectors):
    with pytest.raises(CaseError):
        participation_values(vectors, DenseMetric(np.eye(2)), np.eye(2))


@pytest.mark.parametrize(
    "change",
    [
        "factor",
        "effective",
        "reference",
        "total",
        "fraction",
        "heading",
        "duplicate",
        "nonfinite",
    ],
)
def test_resealed_native_table_tampering_refused(tmp_path, change):
    root = tmp_path / "run"
    shutil.copytree(FIXTURE, root)
    p = root / "native/model.dat"
    text = p.read_text()
    replacements = dict(
        factor=("0.2437398E+00", "0.3437398E+00"),
        effective=("0.5940910E-01", "0.7940910E-01"),
        reference=("0.9248514E-01", "0.7248514E-01"),
        total=("0.8962757E-08", "0.8962757E-01"),
        fraction=("0.6491562E+00", "0.8491562E+00"),
        heading=("P A R T I C I P A T I O N   F A C T O R S", "PARTICIPATION MISSING"),
        duplicate=(
            "P A R T I C I P A T I O N   F A C T O R S",
            "PARTICIPATION FACTORS\nPARTICIPATION FACTORS",
        ),
        nonfinite=("0.2437398E+00", "NaN"),
    )
    a, b = replacements[change]
    assert a in text
    p.write_text(text.replace(a, b, 1))
    report = json.loads((root / "run.json").read_text())
    report["files"]["native/model.dat"] = hashlib.sha256(p.read_bytes()).hexdigest()
    (root / "run.json").write_text(json.dumps(report))
    with pytest.raises(CaseError, match="participation|effective|mass|modal"):
        read_eigen_run(root)


def test_csv_and_vtu_have_units_convention_and_mass_normalized_vectors(tmp_path):
    pytest.importorskip("pyvista")
    loaded = read_eigen_run(FIXTURE)
    original = copy.deepcopy(loaded["result"])
    path = export_eigen_csv(FIXTURE, tmp_path)
    assert "participation_sqrt_kg" in (path / "participation.csv").read_text()
    assert (
        json.loads((path / "participation.json").read_text())["convention"]
        == loaded["participation"]["convention"]
    )
    grid = eigen_grid(loaded, 1)
    matrix, indices = modal_matrix(loaded["request"], FIXTURE)
    x = grid["mass_normalized_mode_kg_minus_half"].ravel()[indices]
    assert x @ matrix.dot(x) == pytest.approx(1, abs=1e-12)
    export_eigen_vtu(FIXTURE, tmp_path / "modal.vtu")
    import pyvista as pv

    saved = pv.read(tmp_path / "modal.vtu")
    np.testing.assert_array_equal(
        saved["normalized_mode_vector"], grid["normalized_mode_vector"]
    )
    np.testing.assert_allclose(
        saved.field_data["free_dof_reference_mass_kg"],
        loaded["participation"]["reference_mass_kg"],
    )
    assert loaded["result"] == original


def test_fully_restrained_axes_have_undefined_fractions_and_zero_mass(tmp_path):
    import zipfile

    root = tmp_path / "constrained-axis"
    with zipfile.ZipFile(
        Path(__file__).parent / "fixtures/modal_study_native/constrained-axis.zip"
    ) as z:
        z.extractall(root)
    loaded = read_eigen_run(root)
    p = loaded["participation"]
    assert p["active_translation_xyz"] == [False, False, True]
    assert p["reference_mass_kg"][:2] == [0.0, 0.0]
    assert all(m["effective_mass_fraction"][:2] == [None, None] for m in p["modes"])
    assert all(m["effective_mass_kg"][:2] == [0.0, 0.0] for m in p["modes"])
    path = export_eigen_csv(root, tmp_path / "csv")
    assert "null" in (path / "participation.json").read_text()
    pytest.importorskip("pyvista")
    grid = eigen_grid(loaded)
    assert np.isnan(grid.field_data["effective_mass_fraction"][:2]).all()
    assert grid.field_data["active_translation_xyz"].tolist() == [0, 0, 1]
