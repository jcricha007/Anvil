"""Analytical shape metrics, region binding and recorded Gmsh mesh replay."""

import csv
import json
from pathlib import Path
from queue import Queue
from unittest.mock import patch
import zipfile
import numpy as np
import pytest
from anvil.cli import main
from anvil.engineering_runs import seal_run
from anvil.io import case_digest
from anvil.mesh_quality import mesh_quality
from anvil.mesh_refinement import (
    RefinedBoxGeometry,
    geometry_recipe,
    read_refined_mesh,
    face_spacing,
)
from anvil.models import CaseError
from anvil.solid_jobs import solid_worker
from anvil.solids import EDGES, SolidGeometry, SolidMesh

EXAMPLE = Path(__file__).parents[1] / "examples/refined-box.json"
FIXTURE = Path(__file__).parent / "fixtures/mesh_refinement_native/xmin.zip"


def recorded(tmp_path):
    root = tmp_path / "archive"
    root.mkdir()
    with zipfile.ZipFile(FIXTURE) as z:
        z.extractall(root)
    return root


def tetra(points):
    pts = list(points) + [(points[i] + points[j]) / 2 for i, j in EDGES]
    return SolidMesh(nodes=np.asarray(pts).tolist(), tetrahedra=[list(range(10))])


def test_regular_tet_quality_units_and_transform():
    points = np.array(
        [[0, 0, 0], [1, 0, 0], [0.5, 3**0.5 / 2, 0], [0.5, 3**0.5 / 6, (2 / 3) ** 0.5]]
    )
    base = mesh_quality(tetra(points))["fields"]
    m = mesh_quality(tetra(np.roll(points, 1, axis=1) * 3 + [12, -9, 6]))["fields"]
    assert base["corner_mean_ratio"][0] == pytest.approx(1)
    assert base["min_sampled_normalized_jacobian"][0] == pytest.approx(1 / np.sqrt(2))
    for key in ("corner_mean_ratio", "min_sampled_normalized_jacobian"):
        assert m[key] == pytest.approx(base[key])
    assert base["volume_m3"] == pytest.approx([np.sqrt(2) / 12])
    assert m["volume_m3"] == pytest.approx([27 * base["volume_m3"][0]])
    assert m["max_corner_edge_m"] == pytest.approx([3])


def test_curved_midsides_and_sliver_detected():
    pts = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]], float)
    straight = tetra(pts)
    data = straight.model_dump(mode="json")
    data["nodes"][4][1] = 0.1
    a, b = [
        mesh_quality(m)["fields"] for m in (straight, SolidMesh.model_validate(data))
    ]
    assert b["corner_mean_ratio"] == pytest.approx(a["corner_mean_ratio"])
    assert (
        b["min_sampled_normalized_jacobian"][0]
        < a["min_sampled_normalized_jacobian"][0]
    )
    pts[3] = [0.3, 0.3, 0.0001]
    sliver = mesh_quality(tetra(pts))["fields"]
    assert (
        sliver["corner_mean_ratio"][0] < 0.01
        and sliver["min_sampled_normalized_jacobian"][0] < 0.001
    )


@pytest.mark.parametrize(
    "change",
    [
        {"shape": "cylinder"},
        {"region": "face_12"},
        {"fine_size_m": 0.018},
        {"fine_size_m": 1e-6},
        {"transition_m": 0.003},
        {"transition_m": 1.0},
        {"width_m": 100},
        {"fine_size_m": float("inf")},
    ],
)
def test_reject_invalid_local_fields(change):
    data = json.loads(EXAMPLE.read_text())
    data.update(change)
    with pytest.raises(ValueError):
        geometry_recipe(data)
    assert type(geometry_recipe({"shape": "box"})) is SolidGeometry


def test_portable_inspection_csv_stale_mesh_and_cli(tmp_path, capsys):
    root = recorded(tmp_path)
    mesh, evidence = read_refined_mesh(root)
    assert evidence["quality"]["mesh_sha256"] == case_digest(mesh)
    faces = evidence["faces"]
    assert (
        faces["xmin"]["median_facet_area_m2"]
        < 0.4 * faces["xmax"]["median_facet_area_m2"]
    )
    assert faces["xmin"]["area_m2"] == pytest.approx(0.04**2)
    assert (
        main(["mesh-quality", str(root), "--csv", str(tmp_path / "quality.csv")]) == 0
    )
    assert json.loads(capsys.readouterr().out)["elements"] == len(mesh.tetrahedra)
    with (tmp_path / "quality.csv").open() as stream:
        rows = list(csv.DictReader(stream))
    assert (
        len(rows) == len(mesh.tetrahedra)
        and float(rows[14]["corner_mean_ratio"])
        == evidence["quality"]["fields"]["corner_mean_ratio"][14]
    )
    assert (
        main(
            [
                "mesh-quality",
                str(root / "mesh.json"),
                "--csv",
                str(root / "forbidden.csv"),
            ]
        )
        == 2
    )
    assert not (root / "forbidden.csv").exists()
    assert main(["schema", "refined-box"]) == 0
    # Old project indices cannot be reused on the new mesh.
    from anvil.structural_projects import StructuralProject

    data = json.loads((EXAMPLE.parent / "structural-project.json").read_text())
    data["mesh"] = mesh.model_dump(mode="json")
    with pytest.raises(ValueError, match="selections must be explicitly rebuilt"):
        StructuralProject.model_validate(data)


@pytest.mark.parametrize(
    "mutation",
    [
        "quality",
        "request",
        "face_swap",
        "incomplete_face",
        "progress",
        "manifest",
        "added",
        "linked",
        "artifact",
        "status",
    ],
)
def test_resealed_mismatch_refused(tmp_path, mutation):
    root = recorded(tmp_path)
    report = json.loads((root / "run.json").read_text())
    if mutation == "quality":
        p = root / "quality.json"
        d = json.loads(p.read_text())
        d["quality"]["fields"]["corner_mean_ratio"][0] *= 0.9
    elif mutation == "request":
        p = root / "request.json"
        d = json.loads(p.read_text())
        d["region"] = "xmax"
    elif mutation in ("face_swap", "incomplete_face"):
        p = root / "mesh.json"
        d = json.loads(p.read_text())
        faces = d["face_regions"]
        faces["xmin"] = faces["xmax"] if mutation == "face_swap" else faces["xmin"][1:]
        # Drive the geometric check directly, independently of file checksums.
        with pytest.raises(CaseError, match="face assignment"):
            face_spacing(
                SolidMesh.model_validate(d),
                RefinedBoxGeometry.model_validate_json(EXAMPLE.read_text()),
            )
    elif mutation == "progress":
        p = root / "mesh-progress.json"
        d = {"stage": "generating_linear_mesh"}
    elif mutation == "artifact":
        p = root / "mesh-artifact.json"
        d = json.loads(p.read_text())
        d["parents"] = {"request": "0" * 64}
    else:
        p = None
    if p:
        p.write_text(json.dumps(d))
    if mutation == "manifest":
        del report["files"]["quality.json"]
        (root / "run.json").write_text(json.dumps(report))
    elif mutation == "linked":
        p = root / "mesh.json"
        external = tmp_path / "external.json"
        p.rename(external)
        try:
            p.symlink_to(external)
        except OSError:
            pytest.skip("Platform disallows symbolic links")
    else:
        if mutation == "added":
            (root / "unexpected.dat").write_text("extra")
        if mutation == "status":
            report["passed"] = False
        seal_run(root, report)
    with pytest.raises((CaseError, ValueError)):
        read_refined_mesh(root)


def test_worker_binds_returned_mesh_to_selected_face(tmp_path):
    root = recorded(tmp_path)
    r = RefinedBoxGeometry.model_validate_json(EXAMPLE.read_text())
    q = Queue()
    with patch("anvil.solid_meshing.mesh_solid", return_value=root) as solve:
        solid_worker(q, "mesh", r, tmp_path, {})
        _, path, mesh, error = q.get_nowait()
        assert (
            path == root
            and mesh.provenance["refinement"]["region"] == "xmin"
            and error is None
        )
        solve.assert_called_once_with(r, tmp_path)
        solid_worker(q, "mesh", r.model_copy(update={"region": "xmax"}), tmp_path, {})
        assert "mismatch" in str(q.get_nowait()[-1])
