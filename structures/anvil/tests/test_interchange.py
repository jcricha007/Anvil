"""Interchange semantics, real format readers, topology and portable source binding."""

import copy, hashlib, json, os, shutil
from pathlib import Path
import numpy as np
import pytest
from anvil.interchange import InterchangeRequest, import_interchange, read_interchange
from anvil.mesh_interchange import read_inp, import_volume
from anvil.models import CaseError
from anvil.solids import FACES, SolidMesh
from anvil.workflow import ExchangeArtifact, WorkflowProject

FIXTURE = Path(__file__).parent / "fixtures/solid_native/request.json"


def inp_file(path, *, linear=False):
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))["mesh"]
    ids = [101 + i * 7 for i in range(10)]
    n = 4 if linear else 10
    text = "*HEADING\nOriginal ANVIL test mesh\n*NODE\n"
    text += "\n".join(
        ",".join(map(str, [ids[i], *np.asarray(x) * 1000]))
        for i, x in enumerate(data["nodes"][:n])
    )
    text += f'\n*ELEMENT, TYPE={"C3D4" if linear else "C3D10"}, ELSET=BODY\n43, '
    text += ",".join(str(i) for i in ids[: min(n, 6)])
    if n > 6:
        text += ",\n" + ",".join(str(i) for i in ids[6:])
    text += "\n*NSET, NSET=BASE\n" + ",".join(str(ids[i]) for i in FACES[0] if i < n)
    text += "\n*NSET,NSET=ALIAS\nBASE\n*SURFACE,TYPE=ELEMENT,NAME=BASE_FACE\nBODY,S1\n*MATERIAL,NAME=IGNORED\n*ELASTIC\n70e9,.3\n"
    path.write_text(text, encoding="utf-8")
    return path


@pytest.mark.parametrize("linear", [False, True])
def test_ntop_style_inp_sets_units_promotion_and_archive(tmp_path, linear):
    source = inp_file(tmp_path / "ntop.inp", linear=linear)
    folder = import_interchange(
        InterchangeRequest(source=str(source)), tmp_path / "runs"
    )
    loaded = read_interchange(folder)
    mesh = loaded["value"]
    assert len(mesh.nodes) == 10
    np.testing.assert_allclose(
        mesh.nodes, json.loads(FIXTURE.read_text())["mesh"]["nodes"]
    )
    assert mesh.face_regions["BASE_FACE"] == [(0, 1)]
    assert len(mesh.region_nodes("BASE_FACE")) == 6
    assert len(mesh.provenance["imported_node_sets"]["BASE"]) == (3 if linear else 6)
    assert (
        mesh.provenance["imported_node_sets"]["ALIAS"]
        == mesh.provenance["imported_node_sets"]["BASE"]
    )
    assert mesh.provenance["imported_element_sets"]["BODY"] == [0]
    assert mesh.provenance["linear_promoted_to_quadratic"] is linear
    assert mesh.provenance["original_element_ids"] == [43]
    assert "MATERIAL" in mesh.provenance["ignored_keywords"]
    assert loaded["artifact"].kind == "volume_mesh"
    shutil.rmtree(tmp_path / "runs" / "nonexistent", ignore_errors=True)
    source.unlink()
    copy_to = tmp_path / "portable"
    shutil.copytree(folder, copy_to)
    assert read_interchange(copy_to)["value"] == mesh


@pytest.mark.parametrize(
    "mutation",
    [
        "include",
        "transform",
        "element",
        "missing-node",
        "surface",
        "duplicate-node",
        "cycle",
    ],
)
def test_inp_rejects_unsupported_or_ambiguous_geometry(tmp_path, mutation):
    path = inp_file(tmp_path / "bad.inp")
    text = path.read_text()
    text = {
        "include": text + "*INCLUDE,INPUT=other.inp\n",
        "transform": text + "*INSTANCE,NAME=placed,PART=body\n1,2,3\n",
        "element": text.replace("TYPE=C3D10", "TYPE=C3D10M"),
        "missing-node": text.replace("43, 101", "43, 9999"),
        "surface": text.replace("BODY,S1", "BODY,S5"),
        "duplicate-node": text + "*NODE\n101,0,0,0\n",
        "cycle": text + "*NSET,NSET=LOOP\nLOOP\n",
    }[mutation]
    path.write_text(text)
    with pytest.raises((CaseError, ValueError)):
        import_volume(path, "mm")


def test_shared_edge_midpoints_and_generated_node_sets(tmp_path):
    path = tmp_path / "two.inp"
    path.write_text(
        "*NODE\n10,0,0,0\n20,1,0,0\n30,0,1,0\n40,0,0,1\n50,0,0,-1\n*ELEMENT,TYPE=C3D4\n91,10,20,30,40\n92,10,30,20,50\n*NSET,NSET=ALL,GENERATE\n10,50,10\n"
    )
    mesh = import_volume(path, "m")
    assert len(mesh.nodes) == 14  # five corners, nine shared edges
    assert len(mesh.provenance["imported_node_sets"]["ALL"]) == 5
    assert len(mesh.tetrahedra) == 2


def msh_file(path):
    mesh = json.loads(FIXTURE.read_text())["mesh"]
    # Gmsh's last two quadratic edge nodes differ from CalculiX/VTK.
    t = [i + 1 for i in [0, 1, 2, 3, 4, 5, 6, 7, 9, 8]]
    lines = [
        "$MeshFormat",
        "2.2 0 8",
        "$EndMeshFormat",
        "$PhysicalNames",
        "1",
        '2 7 "BASE_FACE"',
        "$EndPhysicalNames",
        "$Nodes",
        "10",
    ]
    lines += [
        f"{i+1} " + " ".join(str(v) for v in xyz) for i, xyz in enumerate(mesh["nodes"])
    ]
    lines += [
        "$EndNodes",
        "$Elements",
        "2",
        "1 9 2 7 1 1 3 2 7 6 5",
        "2 11 2 9 1 " + " ".join(map(str, t)),
        "$EndElements",
    ]
    path.write_text("\n".join(lines) + "\n")
    return path


def test_actual_meshio_gmsh_order_and_named_surface(tmp_path):
    pytest.importorskip("meshio")
    mesh = import_volume(msh_file(tmp_path / "one.msh"), "m")
    np.testing.assert_array_equal(mesh.tetrahedra, [list(range(10))])
    assert mesh.face_regions["BASE_FACE"] == [(0, 1)]
    assert mesh.provenance["meshio_version"] == "3.0.0"


@pytest.mark.parametrize("binary", [False, True])
def test_native_vtu_reader_ascii_and_compressed_raw(tmp_path, binary):
    pv = pytest.importorskip("pyvista")

    mesh = json.loads(FIXTURE.read_text())["mesh"]
    path = tmp_path / "one.vtu"
    grid = pv.UnstructuredGrid(
        np.array([[10, *mesh["tetrahedra"][0]]]),
        np.array([24], dtype=np.uint8),
        np.array(mesh["nodes"]),
    )
    grid.save(path, binary=binary)
    parsed = import_volume(path, "m")
    np.testing.assert_allclose(parsed.nodes, mesh["nodes"])
    np.testing.assert_array_equal(parsed.tetrahedra, mesh["tetrahedra"])
    assert parsed.provenance["reader"] == "PyVista/VTK"


@pytest.mark.parametrize("suffix", ["stl", "obj", "ply", "3mf"])
def test_actual_trimesh_surface_preview_and_reopen(tmp_path, suffix):
    trimesh = pytest.importorskip("trimesh")

    box = trimesh.creation.box(extents=[100, 50, 25])
    box.units = "mm"
    path = tmp_path / ("box." + suffix)
    if suffix == "3mf":
        path.write_bytes(trimesh.exchange.threemf.export_3MF(trimesh.Scene(box)))
    else:
        box.export(path)
    folder = import_interchange(
        InterchangeRequest(mode="surface", source=str(path), units="mm"),
        tmp_path / "runs",
    )
    loaded = read_interchange(folder)
    surface = loaded["value"]
    assert surface["analysis_ready"] is False
    assert surface["watertight"] is True
    assert surface["components"] == 1
    np.testing.assert_allclose(
        np.ptp(surface["vertices"], axis=0), [0.1, 0.05, 0.025], atol=1e-8
    )
    assert loaded["artifact"].kind == "surface_mesh"


def test_open_surface_is_preview_only(tmp_path):
    pytest.importorskip("trimesh")
    p = tmp_path / "open.obj"
    p.write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")
    folder = import_interchange(
        InterchangeRequest(mode="surface", source=str(p), units="m"), tmp_path / "runs"
    )
    value = read_interchange(folder)["value"]
    assert value["watertight"] is False and value["analysis_ready"] is False


@pytest.mark.parametrize("name", ["mesh.json", "source.inp", "artifact.json"])
def test_import_archive_detects_modified_payloads(tmp_path, name):
    folder = import_interchange(
        InterchangeRequest(source=str(inp_file(tmp_path / "source.inp"))),
        tmp_path / "runs",
    )
    with (folder / name).open("ab") as stream:
        stream.write(b"\n")
    with pytest.raises(CaseError, match="checksum"):
        read_interchange(folder)


def test_exchange_hash_and_workflow_type_cycle_validation(tmp_path):
    p = tmp_path / "mesh.json"
    p.write_text("{}")
    artifact = ExchangeArtifact(
        kind="volume_mesh",
        payload="mesh.json",
        sha256=hashlib.sha256(p.read_bytes()).hexdigest(),
    )
    assert artifact.verify(tmp_path) == p
    p.write_text('{"changed":true}')
    with pytest.raises(CaseError, match="stale"):
        artifact.verify(tmp_path)
    project = {
        "systems": [
            {
                "id": "geometry",
                "application": "host",
                "analysis": "geometry",
                "outputs": {"cad": "cad_geometry"},
            },
            {
                "id": "fea",
                "application": "anvil",
                "analysis": "static",
                "inputs": {"geometry": "cad_geometry"},
                "outputs": {"results": "analysis_result"},
            },
        ],
        "links": [
            {
                "source": "geometry",
                "output": "cad",
                "target": "fea",
                "input": "geometry",
            }
        ],
    }
    assert WorkflowProject.model_validate(project)
    bad = copy.deepcopy(project)
    bad["systems"][1]["inputs"]["geometry"] = "volume_mesh"
    with pytest.raises(ValueError, match="types"):
        WorkflowProject.model_validate(bad)
    loop = {
        "systems": [
            {
                "id": i,
                "application": "test",
                "analysis": "test",
                "inputs": {"in": "scalar_field"},
                "outputs": {"out": "scalar_field"},
            }
            for i in ["a", "b"]
        ],
        "links": [
            {"source": "a", "output": "out", "target": "b", "input": "in"},
            {"source": "b", "output": "out", "target": "a", "input": "in"},
        ],
    }
    with pytest.raises(ValueError, match="cycle"):
        WorkflowProject.model_validate(loop)


def test_3mf_embedded_units_and_instance_placements(tmp_path):
    trimesh = pytest.importorskip("trimesh")

    box = trimesh.creation.box(extents=[1, 1, 1])
    box.units = "mm"
    scene = trimesh.Scene()
    scene.add_geometry(box, node_name="first")
    scene.add_geometry(
        box,
        node_name="second",
        transform=trimesh.transformations.translation_matrix([2, 0, 0]),
    )
    source = tmp_path / "instances.3mf"
    source.write_bytes(trimesh.exchange.threemf.export_3MF(scene))
    folder = import_interchange(
        InterchangeRequest(mode="surface", source=str(source), units="m"),
        tmp_path / "runs",
    )
    value = read_interchange(folder)["value"]
    np.testing.assert_allclose(
        np.ptp(value["vertices"], axis=0), [0.003, 0.001, 0.001], atol=1e-10
    )
    assert value["components"] == 2
    assert value["source_units"] == "mm"


def test_cli_import_schematic_and_contracts(tmp_path, capsys):
    from anvil.cli import main

    for kind in ["interchange", "exchange-artifact", "workflow-project"]:
        assert main(["schema", kind]) == 0
        assert (
            json.loads(capsys.readouterr().out)["properties"]["schema_version"]["const"]
            == "1.0"
        )
    source = inp_file(tmp_path / "source.inp")
    assert (
        main(["import-solid-mesh", str(source), "--output", str(tmp_path / "runs")])
        == 0
    )
    folder = json.loads(capsys.readouterr().out)["directory"]
    assert main(["inspect-import", folder]) == 0
    assert json.loads(capsys.readouterr().out)["artifact"]["kind"] == "volume_mesh"
    project = Path(__file__).parents[1] / "examples/workflow-schematic.json"
    assert main(["validate-workflow", str(project)]) == 0
    assert json.loads(capsys.readouterr().out)["executed"] is False


def test_artifact_reports_changed_upstream_inputs():
    artifact = ExchangeArtifact(
        kind="volume_mesh",
        payload="mesh.json",
        sha256="a" * 64,
        parents={"geometry": "b" * 64},
    )
    assert artifact.stale_parents({"geometry": "b" * 64}) == []
    assert artifact.stale_parents({"geometry": "c" * 64}) == ["geometry"]
    assert artifact.stale_parents({}) == ["geometry"]
