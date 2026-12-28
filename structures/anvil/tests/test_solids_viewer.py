"""VTK data mapping and portable export, independent of a native solver process."""

import numpy as np
import pytest
from test_solids import case, archive


def test_vtk_roundtrip_quadratic_order_and_fields(tmp_path, case):
    pv = pytest.importorskip("pyvista")
    from anvil.solid_viewer import export_solid_vtu, solid_grid
    from anvil.solid_archives import read_solid_run

    root = archive(tmp_path, case)
    loaded = read_solid_run(root)
    output = export_solid_vtu(root, tmp_path / "output" / "solid.vtu")
    grid = pv.read(output)
    assert grid.celltypes.tolist() == [pv.CellType.QUADRATIC_TETRA]
    assert grid.get_cell(0).point_ids == list(range(10))
    np.testing.assert_allclose(
        grid["nodal_von_mises_pa"], loaded["result"]["nodal_von_mises_pa"]
    )
    np.testing.assert_allclose(
        grid["displacement_m"], loaded["result"]["displacement_m"]
    )
    assert grid.clip(normal="x").n_cells > 0
    assert grid.slice(normal="x").n_cells > 0
    warped = grid.warp_by_vector("displacement_m", factor=10)
    np.testing.assert_allclose(
        warped.points,
        np.array(case.mesh.nodes) + 10 * np.array(loaded["result"]["displacement_m"]),
    )
    assert solid_grid(case).n_cells == 1


@pytest.mark.skipif(
    __import__("os").environ.get("ANVIL_VIEWER_TEST") != "1",
    reason="Set ANVIL_VIEWER_TEST=1 for real VTK rendering and interactive control qualification",
)
def test_viewer_render_and_control_lifecycle(tmp_path, case, monkeypatch):
    pv = pytest.importorskip("pyvista")
    from anvil.solid_viewer import view

    root = archive(tmp_path, case)
    original_show = pv.Plotter.show

    def show(plot, **kwargs):
        # Invoke registered application controls through real VTK actors/widgets.
        for key in ["f", "c", "f", "s", "f", "r", "c", "r"]:
            for callback in plot.iren._key_press_event_callbacks[key]:
                callback()
        assert "clipped" not in plot.actors
        original_show(
            plot,
            screenshot=str(tmp_path / "controls.png"),
            auto_close=True,
            interactive=False,
        )

    monkeypatch.setattr(pv.Plotter, "show", show)
    view(root)
    assert (tmp_path / "controls.png").stat().st_size > 5000
