"""Opt-in native CAD/mesh qualification; does not require a CalculiX executable."""

import os, subprocess, sys
from pathlib import Path
import numpy as np
import pytest
from anvil.solids import SolidGeometry, SolidMesh
from anvil.solid_meshing import mesh_solid
from anvil.mystran_native import NativeCheckError

pytestmark = pytest.mark.skipif(
    os.environ.get("ANVIL_GMSH_TEST") != "1",
    reason="Set ANVIL_GMSH_TEST=1 with the solids/Gmsh extra for native volume meshing",
)


@pytest.fixture(autouse=True)
def short_native_workspace(monkeypatch):
    # Qualify the Windows execution policy for real primitive/STEP meshes and
    # failed imports on every platform, independently of the archive location.
    from anvil import solid_meshing

    original = solid_meshing._mesh_workspace
    monkeypatch.setattr(
        solid_meshing,
        "_mesh_workspace",
        lambda archive, report: original(archive, report, short_path=True),
    )


def step_file(tmp_path, two_bodies=False):
    target = tmp_path / "solid.step"
    script = (
        "import gmsh,sys;gmsh.initialize();gmsh.model.occ.addBox(0,0,0,300,50,50);"
        + ("gmsh.model.occ.addBox(500,0,0,300,50,50);" if two_bodies else "")
        + "gmsh.model.occ.synchronize();gmsh.write(sys.argv[1]);gmsh.finalize()"
    )
    subprocess.run(
        [sys.executable, "-c", script, str(target)], check=True, capture_output=True
    )
    return target


@pytest.mark.parametrize("unit", ["m", "mm", "cm", "in"])
def test_single_body_step_unit_conversion_and_boundaries(tmp_path, unit):
    source = step_file(tmp_path)
    folder = mesh_solid(
        SolidGeometry(shape="step", step_units=unit, mesh_size_m=0.04),
        tmp_path,
        step_file=source,
    )
    mesh = SolidMesh.model_validate_json(
        (folder / "mesh.json").read_text(encoding="utf-8")
    )
    np.testing.assert_allclose(np.ptp(mesh.nodes, axis=0), [0.3, 0.05, 0.05], rtol=1e-8)
    assert {"xmin", "xmax", "ymin", "ymax", "zmin", "zmax"} <= mesh.face_regions.keys()
    assert len(mesh.provenance["step_sha256"]) == 64
    assert mesh.provenance["mesh_volume_m3"] == pytest.approx(0.00075, rel=1e-8)


def test_curved_cylinder_mesh_and_volume(tmp_path):
    folder = mesh_solid(
        SolidGeometry(
            shape="cylinder", length_m=0.3, radius_m=0.025, mesh_size_m=0.025
        ),
        tmp_path,
    )
    mesh = SolidMesh.model_validate_json(
        (folder / "mesh.json").read_text(encoding="utf-8")
    )
    assert mesh.provenance["mesh_volume_m3"] == pytest.approx(
        np.pi * 0.025**2 * 0.3, rel=0.02
    )
    assert {"xmin", "xmax"} <= mesh.face_regions.keys()


def test_assembly_rejected_and_diagnostics_retained(tmp_path):
    source = step_file(tmp_path, True)
    with pytest.raises(NativeCheckError) as exc:
        mesh_solid(
            SolidGeometry(shape="step", mesh_size_m=0.04), tmp_path, step_file=source
        )
    folder = exc.value.directory
    assert (folder / "source.step").is_file()
    assert "watertight solid body" in (folder / "mesh.stderr.log").read_text()
    import json

    report = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    assert "2 solid bodies" in report["error"]
    assert "mesh-error.json" in report["files"]
    assert "mesh-progress.json" in report["files"]


def test_vulcan_step_import_preserves_trimmed_body_validity(tmp_path):
    pytest.importorskip('OCP')
    import hashlib, json
    from anvil.aircraft_presets import write_vulcan, vulcan_preview
    from anvil.cad_import import inspect_cad
    from anvil.cad_volume import adaptive_volume
    source = write_vulcan(tmp_path)
    folder = inspect_cad(SolidGeometry(shape='step', step_units='mm'), source, tmp_path/'runs')
    info = json.loads((folder/'cad-inspection.json').read_text())
    assert info['body_count'] == 1
    assert info['normalization_target_units'] == 'm'
    assert info['requested_units'] == 'mm'
    # The former import-to-mm/dilate-to-m path creates an intersecting wire on
    # face 3. This independent validity/integration check must reject that body.
    volume = adaptive_volume(folder/'geometry.brep')
    assert max(volume['estimated_relative_errors'][-2:]) <= 1e-5
    assert volume['volume_m3'] == pytest.approx(.0310380344692, rel=1e-8)
    assert hashlib.sha256(source.read_bytes()).hexdigest() == vulcan_preview()['step_sha256']


def test_vulcan_narrow_bands_produce_a_valid_volume_mesh(tmp_path):
    pytest.importorskip('OCP')
    from anvil.aircraft_presets import write_vulcan, vulcan_preview
    source = write_vulcan(tmp_path)
    folder = mesh_solid(SolidGeometry(shape='step', step_units='mm',
                        mesh_size_m=.04, cad_mesh_profile='thin_features'),
                        tmp_path/'runs', step_file=source, timeout_s=180)
    mesh = SolidMesh.model_validate_json((folder/'mesh.json').read_bytes())
    evidence = mesh.provenance
    assert evidence['step_sha256'] == vulcan_preview()['step_sha256']
    assert evidence['cad_feature_sizing']['narrow_band_faces']
    assert evidence['cad_feature_sizing']['seam_node_counts']
    assert evidence['displacement_verification'] == 'calculix-dat-rounding-intervals'
    assert abs(evidence['mesh_volume_m3']/evidence['cad_volume_m3']-1) < .02
    assert mesh.nodes and mesh.tetrahedra and mesh.face_regions
    assert (folder/'cad-feature-sizing.json').is_file()
