import os
from pathlib import Path
import pytest
from anvil.mesh_refinement import BOX_FACES, RefinedBoxGeometry, read_refined_mesh
from anvil.solid_meshing import mesh_solid


@pytest.mark.skipif(
    os.environ.get("ANVIL_GMSH_TEST") != "1",
    reason="Set ANVIL_GMSH_TEST=1 for fresh Gmsh refinement",
)
@pytest.mark.parametrize("face", BOX_FACES)
def test_realized_refinement_on_each_box_face(tmp_path, face):
    request = RefinedBoxGeometry(
        length_m=0.12,
        width_m=0.04,
        height_m=0.04,
        mesh_size_m=0.018,
        region=face,
        fine_size_m=0.006,
        transition_m=0.02,
    )
    directory = mesh_solid(request, tmp_path)
    mesh, evidence = read_refined_mesh(directory, expected=request)
    faces = evidence["faces"]
    other = face[0] + ("min" if face.endswith("max") else "max")
    assert (
        faces[face]["median_facet_area_m2"]
        < 0.65 * faces[other]["median_facet_area_m2"]
    )
    assert len(mesh.tetrahedra) == evidence["quality"]["elements"]


def test_native_refinement_response(tmp_path):
    if os.environ.get("ANVIL_GMSH_TEST") != "1" or not os.environ.get(
        "ANVIL_CALCULIX_EXECUTABLE"
    ):
        pytest.skip(
            "Set native CalculiX and Gmsh gates for fresh structural qualification"
        )
    from anvil.refinement_acceptance import refinement_acceptance

    report = refinement_acceptance(tmp_path)
    assert report["passed"], report
    read_refined_mesh(Path(report["launch_mesh"]))
