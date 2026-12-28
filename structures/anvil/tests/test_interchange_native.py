"""Actual CAD kernels/readers/native solver; mocked adapters do not qualify these."""

import json, os, subprocess, sys
from pathlib import Path
import numpy as np
import pytest
from anvil.cad_import import inspect_cad
from anvil.solid_meshing import mesh_solid
from anvil.solids import SolidGeometry, SolidMesh, SolidCase
from anvil.workflow import ExchangeArtifact
from anvil.models import CaseError

FIXTURES = Path(__file__).parent / "fixtures"
CAD_ENABLED = os.environ.get("ANVIL_GMSH_TEST") == "1"


def cad_file(tmp_path, suffix="step", two=False):
    target = tmp_path / ("cad." + suffix)
    script = (
        "import gmsh,sys;gmsh.initialize([],readConfigFiles=False,run=False);"
        "gmsh.model.occ.addBox(0,0,0,300,50,50);"
        + ("gmsh.model.occ.addBox(400,0,0,300,50,50);" if two else "")
        + "gmsh.model.occ.synchronize();gmsh.write(sys.argv[1]);gmsh.finalize()"
    )
    subprocess.run(
        [sys.executable, "-c", script, str(target)], check=True, capture_output=True
    )
    return target


@pytest.mark.skipif(
    not CAD_ENABLED, reason="Set ANVIL_GMSH_TEST=1 for real CAD qualification"
)
@pytest.mark.parametrize("kind", ["step", "iges", "brep"])
def test_actual_cad_import_inspect_normalized_artifact_and_mesh(tmp_path, kind):
    source = (
        FIXTURES / "interchange/box-mm.iges"
        if kind == "iges"
        else cad_file(tmp_path, kind)
    )
    request = SolidGeometry(shape=kind, step_units="mm", mesh_size_m=0.04)
    folder = inspect_cad(request, source, tmp_path / "inspections", heal=kind == "iges")
    info = json.loads((folder / "cad-inspection.json").read_text())
    assert info["body_count"] == 1
    assert info["bodies"][0]["volume_m3"] == pytest.approx(0.00075, rel=1e-9)
    artifact = ExchangeArtifact.model_validate_json(
        (folder / "artifact.json").read_text()
    )
    assert artifact.kind == "cad_geometry"
    artifact.verify(folder)
    meshed = mesh_solid(
        request,
        tmp_path / "meshes",
        cad_file=source,
        body_index=0,
        heal=kind == "iges",
        expected_cad_sha256=info["source_sha256"],
    )
    mesh = SolidMesh.model_validate_json((meshed / "mesh.json").read_text())
    assert mesh.provenance["selected_body_index"] == 0
    assert mesh.provenance["mesh_volume_m3"] == pytest.approx(0.00075, rel=1e-8)
    np.testing.assert_allclose(np.ptp(mesh.nodes, axis=0), [0.3, 0.05, 0.05], rtol=1e-8)
    # The shared CAD port always publishes unitless BREP explicitly in SI.
    normalized = mesh_solid(
        SolidGeometry(shape="brep", step_units="m", mesh_size_m=0.04),
        tmp_path / "normalized",
        cad_file=folder / "geometry.brep",
    )
    value = SolidMesh.model_validate_json((normalized / "mesh.json").read_text())
    assert value.provenance["mesh_volume_m3"] == pytest.approx(0.00075, rel=1e-8)


@pytest.mark.skipif(not CAD_ENABLED, reason="Set ANVIL_GMSH_TEST=1 for body selection")
def test_select_one_body_from_multi_body_step_and_bind_source(tmp_path):
    source = cad_file(tmp_path, two=True)
    request = SolidGeometry(shape="step", mesh_size_m=0.04)
    folder = inspect_cad(request, source, tmp_path / "inspection")
    info = json.loads((folder / "cad-inspection.json").read_text())
    assert info["body_count"] == 2
    result = mesh_solid(
        request,
        tmp_path / "meshes",
        cad_file=source,
        body_index=1,
        expected_cad_sha256=info["source_sha256"],
    )
    mesh = SolidMesh.model_validate_json((result / "mesh.json").read_text())
    np.testing.assert_allclose(np.min(mesh.nodes, axis=0), [0.4, 0, 0], atol=1e-9)
    np.testing.assert_allclose(np.max(mesh.nodes, axis=0), [0.7, 0.05, 0.05], atol=1e-9)
    source.write_bytes(source.read_bytes() + b"\n")
    with pytest.raises(Exception, match="changed after inspection"):
        mesh_solid(
            request,
            tmp_path / "rejected",
            cad_file=source,
            body_index=1,
            expected_cad_sha256=info["source_sha256"],
        )


@pytest.mark.skipif(
    not CAD_ENABLED, reason="Set ANVIL_GMSH_TEST=1 for native Gmsh interchange"
)
@pytest.mark.parametrize("format_version", [2.2, 4.1])
def test_native_gmsh_meshio_quadratic_order_and_physical_faces(
    tmp_path, format_version
):
    from anvil.mesh_interchange import import_volume

    source = tmp_path / "native.msh"
    script = """import gmsh,sys
from pathlib import Path
gmsh.initialize([],readConfigFiles=False,run=False)
gmsh.model.occ.addBox(0,0,0,.3,.05,.05)
gmsh.model.occ.synchronize()
gmsh.model.addPhysicalGroup(3,[1],1)
gmsh.model.setPhysicalName(3,1,'BODY')
gmsh.model.addPhysicalGroup(2,[1],7)
gmsh.model.setPhysicalName(2,7,'CLAMP')
gmsh.option.setNumber('Mesh.MeshSizeMin',.04)
gmsh.option.setNumber('Mesh.MeshSizeMax',.04)
gmsh.model.mesh.generate(3)
gmsh.model.mesh.setOrder(2)
gmsh.option.setNumber('Mesh.MshFileVersion',float(sys.argv[2]))
gmsh.write(sys.argv[1])
gmsh.finalize()
"""
    subprocess.run(
        [sys.executable, "-c", script, str(source), str(format_version)],
        check=True,
        capture_output=True,
    )
    mesh = import_volume(source, "m")
    assert "CLAMP" in mesh.face_regions
    assert len(mesh.tetrahedra) > 1
    np.testing.assert_allclose(
        np.ptp(mesh.nodes, axis=0), [0.3, 0.05, 0.05], atol=1e-10
    )


@pytest.mark.skipif(
    not os.environ.get("ANVIL_CALCULIX_EXECUTABLE"),
    reason="Native imported-mesh solve requires CalculiX 2.23",
)
def test_imported_inp_preserves_native_solution(tmp_path):
    from test_interchange import inp_file
    from anvil.mesh_interchange import import_volume
    from anvil.calculix import solve_solid, read_native_solid
    from anvil.solid_archives import read_solid_run

    data = json.loads((FIXTURES / "solid_native/request.json").read_text())
    original = SolidCase.model_validate(data)
    imported = import_volume(inp_file(tmp_path / "ntop.inp"), "mm")
    case = SolidCase.model_validate({**data, "mesh": imported})
    loaded = read_solid_run(solve_solid(case, tmp_path / "runs"))
    raw = read_native_solid(original, FIXTURES / "solid_native/native")
    assert loaded["result"]["passed"]
    np.testing.assert_allclose(
        loaded["result"]["displacement_m"], raw["displacement_m"], rtol=2e-5, atol=1e-12
    )


@pytest.mark.skipif(
    os.name != "nt" or os.environ.get("ANVIL_SW_IMPORT_TEST") != "1",
    reason="Windows SolidWorks acceptance requires ANVIL_SW_IMPORT_TEST=1 and ANVIL_SOLIDWORKS_PART",
)
@pytest.mark.parametrize(
    "model_env", ["ANVIL_SOLIDWORKS_PART", "ANVIL_SOLIDWORKS_ASSEMBLY"]
)
def test_native_solidworks_read_only_step_bridge(tmp_path, model_env):
    from anvil.solidworks_bridge import convert_solidworks
    from anvil.mystran_native import _hash

    if not os.environ.get(model_env):
        pytest.skip(f"Set {model_env} to a test model for this native gate")
    source = Path(os.environ[model_env])
    before = _hash(source)
    folder = convert_solidworks(source, tmp_path / "converted")
    assert _hash(source) == before
    assert json.loads((folder / "run.json").read_text())["source_unchanged"]
    checked = inspect_cad(
        SolidGeometry(shape="step"), folder / "converted.step", tmp_path / "inspection"
    )
    info = json.loads((checked / "cad-inspection.json").read_text())
    assert info["body_count"] >= 1


@pytest.mark.skipif(not CAD_ENABLED, reason="Set ANVIL_GMSH_TEST=1 for IGES sewing")
def test_iges_sewing_reconstructs_closed_shell_without_removing_features(tmp_path):
    source = FIXTURES / "interchange/box-surfaces-mm.iges"
    request = SolidGeometry(shape="iges", mesh_size_m=0.04)
    folder = inspect_cad(request, source, tmp_path / "inspection", heal=True)
    info = json.loads((folder / "cad-inspection.json").read_text())
    assert info["body_count_before_healing"] == 0
    assert info["body_count"] == 1
    assert info["bodies"][0]["volume_m3"] == pytest.approx(0.00075, rel=1e-9)
    result = mesh_solid(request, tmp_path / "meshes", cad_file=source, heal=True)
    assert json.loads((result / "run.json").read_text())["passed"]


@pytest.mark.skipif(
    not CAD_ENABLED, reason="Set ANVIL_GMSH_TEST=1 for IGES unit translation"
)
def test_iges_declared_inches_are_normalized_in_a_fresh_process(tmp_path):
    source = FIXTURES / "interchange/box-in.iges"
    folder = inspect_cad(SolidGeometry(shape="iges", step_units="m"), source, tmp_path)
    info = json.loads((folder / "cad-inspection.json").read_text())
    assert info["bodies"][0]["volume_m3"] == pytest.approx(0.00075, rel=1e-8)
