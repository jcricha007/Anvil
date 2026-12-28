"""Imported-mesh contracts and traditional consistent boundary-load checks."""

import hashlib
import json
from pathlib import Path

import numpy as np
import pytest
from pydantic import ValidationError

from anvil.gmsh_import import import_gmsh
from anvil.io import case_digest, export_run
from anvil.mesh import MeshDefinition, read_mesh, select_coordinate_region, write_mesh
from anvil.models import CaseError
from anvil.regions import MeshProject, build_region_case, read_mesh_project, write_mesh_project
from anvil.service import solve_case

EXAMPLES = Path(__file__).resolve().parents[1]/"examples"
SOURCE = EXAMPLES/"tension-regions-mm.msh"


@pytest.fixture
def project():
    return read_mesh_project(EXAMPLES/"tension-mesh-project.json")


def force_array(case):
    forces = np.zeros((len(case.nodes), 2))
    for load in case.loads:
        forces[load.node] += (load.fx_n, load.fy_n)
    return forces


@pytest.mark.parametrize("units,scale", [("m", 1), ("mm", .001), ("cm", .01), ("in", .0254)])
def test_explicit_units_and_source_trace(units, scale):
    mesh = import_gmsh(SOURCE, units=units)
    assert mesh.nodes[2] == pytest.approx((500*scale, 25*scale))
    assert mesh.source_node_ids == [10, 30, 70, 90, 120, 200]
    assert mesh.source_triangle_ids == [20, 40, 60, 80]
    assert mesh.source.sha256 == hashlib.sha256(SOURCE.read_bytes()).hexdigest()
    assert mesh.edge_regions["right"] == [(1, 2), (2, 3)]
    assert mesh.node_regions == {"anchor": [0]}
    assert mesh.element_regions == {"domain": [0, 1, 2, 3]}


def test_import_orientation_whitespace_unicode_and_z_offset(tmp_path):
    text = SOURCE.read_text(encoding="utf-8").replace("2.2 0 8", "2.2\t 0   8")
    text = text.replace('"right"', '"end — tension"').replace("10 30 70\n", "10 70 30\n")
    lines = text.splitlines()
    start = lines.index("$Nodes") + 2
    for i in range(start, start + 6):
        lines[i] = lines[i].rsplit(" ", 1)[0] + " 50"
    path = tmp_path/"unicode.msh"
    path.write_text("\n".join(lines), encoding="utf-8-sig")
    mesh = import_gmsh(path, units="mm")
    assert mesh.source.plane_z_m == .05
    assert mesh.source.reoriented_triangles == 1
    assert mesh.triangles[0] == (0, 1, 2)
    assert "end — tension" in mesh.edge_regions


@pytest.mark.parametrize("old,new,match", [
    ("2.2 0 8", "4.1 0 8", "Only Gmsh"),
    ("2.2 0 8", "2.2 1 8", "ASCII"),
    ("20 2 2 1 1 10 30 70", "20 3 2 1 1 10 30 70 200", "Element type 3"),
    ("20 2 2 1 1 10 30 70", "20 9 2 1 1 10 30 70", "Element type 9"),
    ("20 2 2 1 1 10 30 70", "20 4 2 1 1 10 30 70 200", "Element type 4"),
    ("10 0 0 0", "30 0 0 0", "Node tags"),
    ("40 2 2", "20 2 2", "Element tags"),
    ("10 30 70\n", "10 30 999\n", "unknown node"),
    ("70 500 25 0", "70 500 25 1", "constant-z"),
    ("$EndNodes", "$EndWrong", "Missing end marker"),
    ("$Nodes\n6", "$Nodes\n7", "Invalid count"),
    ("7 1 2 2 2 30 70", "7 1 2 2 2 10 70", "boundary edges"),
    ("20 2 2 1 1 10 30 70", "20 2 2 1 1 10 10 70", "Invalid triangle"),
    ("40 2 2 1 1 10 70 200", "40 2 2 1 1 10 30 70", "Duplicate triangle"),
    ("30 500 0 0", "30 0 0 0", "Coincident"),
    ("30 500 0 0", "30 nan 0 0", "finite nodes"),
    ("$Nodes\n6", "$Nodes\n20001", "Invalid count"),
    ("$Elements\n9", "$Elements\n120001", "Invalid count"),
])
def test_rejected_meshes(tmp_path, old, new, match):
    path = tmp_path/"bad.msh"
    path.write_text(SOURCE.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")
    with pytest.raises(CaseError, match=match):
        import_gmsh(path, units="mm")


def test_binary_unknown_units_and_file_size_guard(tmp_path, monkeypatch):
    path = tmp_path/"binary.msh"
    path.write_bytes(b"\xff\x00")
    with pytest.raises(CaseError, match="ASCII"):
        import_gmsh(path, units="m")
    with pytest.raises(CaseError, match="explicitly"):
        import_gmsh(SOURCE, units="")
    monkeypatch.setattr("anvil.gmsh_import.MAX_FILE_BYTES", 10)
    with pytest.raises(CaseError, match="import limit"):
        import_gmsh(SOURCE, units="mm")


def test_coordinate_regions_and_portable_roundtrip(project, tmp_path):
    mesh = select_coordinate_region(project.mesh, name="bottom", kind="edges", axis="y", value_m=0, tolerance_m=1e-9)
    assert mesh.edge_regions["bottom"] == [(0, 1)]
    mesh = select_coordinate_region(mesh, name="end nodes", kind="nodes", axis="x", value_m=.5, tolerance_m=1e-9)
    assert mesh.node_regions["end nodes"] == [1, 2, 3]
    assert "bottom" not in project.mesh.edge_regions
    path = write_mesh(mesh, tmp_path/"mesh.json")
    assert read_mesh(path) == mesh
    with pytest.raises(FileExistsError):
        write_mesh(mesh, path)
    with pytest.raises(CaseError, match="already exists"):
        select_coordinate_region(mesh, name="bottom", kind="edges", axis="y", value_m=0, tolerance_m=1e-9)
    for kwargs in (dict(value_m=1, tolerance_m=1e-9), dict(value_m=0, tolerance_m=0), dict(value_m=float("nan"), tolerance_m=1e-9)):
        with pytest.raises(CaseError):
            select_coordinate_region(mesh, name="none", kind="edges", axis="y", **kwargs)


def test_consistent_force_integral_on_unequal_edges(project):
    case = build_region_case(project)
    f = force_array(case)
    # Lengths 25 and 75 mm. Integral N_i*q ds gives 125, 500, 375 N.
    np.testing.assert_allclose(f[[1, 2, 3], 0], [125, 500, 375])
    np.testing.assert_allclose(f.sum(axis=0), [1000, 0])
    xy = np.asarray(case.nodes)
    assert np.sum(xy[:, 0]*f[:, 1] - xy[:, 1]*f[:, 0]) == pytest.approx(-50)
    reverse = project.model_copy(deep=True)
    reverse.mesh.edge_regions["right"] = [(3, 2), (2, 1)]
    np.testing.assert_allclose(force_array(build_region_case(reverse)), f)


def test_traction_and_nodal_force_semantics(project):
    expected = force_array(build_region_case(project))
    data = project.model_dump()
    data["setup"]["edge_forces"] = []
    data["setup"]["edge_tractions"] = [dict(name="traction", region="right", tx_pa=2e6, ty_pa=0)]
    np.testing.assert_allclose(force_array(build_region_case(data)), expected)
    data["setup"]["point_forces"] = [dict(name="anchor load", region="anchor", fx_n_per_node=12, fy_n_per_node=-3)]
    f = force_array(build_region_case(data))
    np.testing.assert_allclose(f[0], [12, -3])
    data["setup"]["thickness_m"] *= 2
    np.testing.assert_allclose(force_array(build_region_case(data))[1:], 2*expected[1:])
    data = project.model_dump()
    data["setup"]["edge_forces"].append(dict(name="second", region="right", total_fx_n=-250))
    np.testing.assert_allclose(force_array(build_region_case(data)), .75*expected)


@pytest.mark.parametrize("mutation,match", [
    (lambda d: d["setup"].update(supports=[]), "No supports"),
    (lambda d: d["setup"]["supports"][0].update(region="missing"), "unknown edges"),
    (lambda d: d["setup"]["supports"][0].update(ux=False, uy=False), "must fix"),
    (lambda d: d["setup"]["supports"][1].update(uy=False, ux=True), "rigid-body"),
    (lambda d: d["setup"]["edge_forces"][0].update(name="Left ux"), "unique"),
    (lambda d: d["mesh"]["edge_regions"].update(right=[(1, 2), (2, 1)]), "duplicate"),
    (lambda d: d["mesh"]["node_regions"].update(empty=[]), "empty"),
    (lambda d: d["mesh"]["node_regions"].update(invalid=[999]), "invalid"),
    (lambda d: d["mesh"].update(source_node_ids=[1]), "Source IDs"),
])
def test_invalid_assignments_or_regions(project, mutation, match):
    data = project.model_dump()
    mutation(data)
    with pytest.raises((CaseError, ValidationError), match=match):
        build_region_case(data)


def test_imported_tension_matches_classical_patch_and_equilibrium(project):
    pytest.importorskip("solidspy")
    case = build_region_case(project)
    result = solve_case(case)
    xy = np.asarray(case.nodes)
    sigma, young, nu = 2e6, 70e9, .33
    exact = np.column_stack((sigma/young*xy[:, 0], -nu*sigma/young*xy[:, 1]))
    np.testing.assert_allclose(result.displacement_m, exact, rtol=2e-11, atol=1e-16)
    np.testing.assert_allclose(result.element_stress_pa, np.tile([sigma, 0, 0], (4, 1)), rtol=2e-11, atol=1e-7)
    assert result.strain_energy_j == pytest.approx(.5*1000*sigma/young*.5, rel=2e-11)
    assert result.force_balance_relative < 1e-11
    assert result.moment_balance_relative < 1e-11
    assert result.free_residual_relative < 1e-11


def test_l_bracket_import_solve_and_trace(project, tmp_path):
    pytest.importorskip("solidspy")
    project = read_mesh_project(EXAMPLES/"l-bracket-mesh-project.json")
    assert project.mesh == import_gmsh(EXAMPLES/"l-bracket-mm.msh", units="mm")
    assert len(project.mesh.nodes) == 133
    assert len(project.mesh.triangles) == 216
    case = build_region_case(project)
    result = solve_case(case)
    assert result.force_balance_relative < 1e-9
    assert result.moment_balance_relative < 1e-9
    assert result.strain_energy_j > 0
    assert np.asarray(result.displacement_m)[-1, 1] < 0
    folder = export_run(case, result, tmp_path, mesh_project=project)
    restored = read_mesh_project(folder/"mesh-project.json")
    assert case_digest(build_region_case(restored)) == result.case_sha256
    manifest = json.loads((folder/"manifest.json").read_text(encoding="utf-8"))
    assert manifest["files"]["mesh-project.json"] == hashlib.sha256((folder/"mesh-project.json").read_bytes()).hexdigest()
    project.setup.edge_forces[0].total_fy_n = -200
    with pytest.raises(CaseError, match="rebuild and solve"):
        export_run(case, result, tmp_path/"stale", mesh_project=project)
    assert not (tmp_path/"stale").exists()


def test_cli_mesh_project_roundtrip_and_utf8(project, tmp_path, capsys):
    from anvil.cli import main
    mesh_path = tmp_path/"mesh.json"
    assert main(["import-mesh", str(SOURCE), "--units", "mm", "--output", str(mesh_path)]) == 0
    capsys.readouterr()
    assert main(["mesh-info", str(mesh_path)]) == 0
    info = json.loads(capsys.readouterr().out)
    assert info["edge_regions"] == {"left": 2, "right": 2}
    project.name = "Tension — UTF-8"
    path = write_mesh_project(project, tmp_path/"project.json")
    assert read_mesh_project(path) == project
    casepath = tmp_path/"case.json"
    assert main(["build-case", str(path), str(casepath)]) == 0
    capsys.readouterr()
    assert main(["solve-project", str(path), "--output", str(tmp_path/"runs")]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert Path(payload["run_directory"], "mesh-project.json").exists()
    for kind in ("mesh", "project", "case", "study"):
        assert main(["schema", kind]) == 0
        assert "$defs" in json.loads(capsys.readouterr().out)
    bad = tmp_path/"bad.json"
    bad.write_bytes(b'\x97')
    assert main(["build-case", str(bad), str(casepath)]) == 2
    assert "UTF-8" in capsys.readouterr().err


def test_mesh_preview_regions_without_display(project, tmp_path):
    from matplotlib.figure import Figure
    from anvil.plotting import draw_mesh
    for kind, name in ((None, None), ("nodes", "anchor"), ("edges", "right"), ("elements", "domain")):
        fig = Figure()
        draw_mesh(fig, project.mesh, kind, name)
        fig.savefig(tmp_path/f"mesh-{kind}.png")
        assert fig.axes[0].get_xlabel() == "x [m]"


def test_crlf_mesh_keeps_geometry_and_hashes_exact_source_bytes(tmp_path):
    path = tmp_path/SOURCE.name
    path.write_bytes(SOURCE.read_bytes().replace(b"\n", b"\r\n"))
    lf, crlf = import_gmsh(SOURCE, units="mm"), import_gmsh(path, units="mm")
    assert crlf.nodes == lf.nodes and crlf.triangles == lf.triangles
    assert crlf.source.sha256 != lf.source.sha256
    assert crlf.source.sha256 == hashlib.sha256(path.read_bytes()).hexdigest()


def test_topology_orphans_and_nonmanifold_edges(project):
    data = project.mesh.model_dump()
    data["nodes"].append((.25, .05))
    data["source_node_ids"] = []
    with pytest.raises(ValidationError, match="Every node"):
        MeshDefinition.model_validate(data)
    with pytest.raises(ValidationError, match="Non-manifold"):
        MeshDefinition(nodes=[(0, 0), (1, 0), (0, 1), (0, -1), (.5, 1)],
                       triangles=[(0, 1, 2), (1, 0, 3), (0, 1, 4)])


def test_node_force_is_per_node_and_multiple_supports_union(project):
    data = project.model_dump()
    data["mesh"]["node_regions"]["end"] = [1, 2, 3]
    data["setup"]["edge_forces"] = []
    data["setup"]["point_forces"] = [dict(name="three points", region="end", fx_n_per_node=10, fy_n_per_node=-2)]
    data["setup"]["supports"].append(dict(name="anchor ux too", region_kind="nodes", region="anchor", ux=True, uy=False))
    case = build_region_case(data)
    assert force_array(case).sum(axis=0) == pytest.approx([30, -6])
    assert [(c.ux, c.uy) for c in case.constraints if c.node == 0] == [(True, True)]


def test_unknown_section_and_unnamed_physical_tags(tmp_path):
    text = SOURCE.read_text(encoding="utf-8")
    path = tmp_path/"mesh.msh"
    path.write_text(text + "$NodeData\n0\n$EndNodeData\n", encoding="utf-8")
    with pytest.raises(CaseError, match="Unsupported section"):
        import_gmsh(path, units="mm")
    start, end = text.index("$PhysicalNames"), text.index("$EndPhysicalNames") + len("$EndPhysicalNames\n")
    path.write_text(text[:start] + text[end:], encoding="utf-8")
    mesh = import_gmsh(path, units="mm")
    assert mesh.node_regions == {"physical-1": [0]}
    assert mesh.edge_regions["physical-2"] == [(1, 2), (2, 3)]
