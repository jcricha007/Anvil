"""Exercise real workbench controls and mesh-quality rendering."""

import sys
from pathlib import Path
from unittest.mock import patch
import zipfile
import numpy as np
from PySide6 import QtWidgets as Q
from anvil.mesh_quality_ui import MeshQualityDialog
from anvil.mesh_refinement import read_refined_mesh, RefinedBoxGeometry
from anvil.solid_qt_ui import SolidWorkbench


def check(output):
    root = output / "mesh"
    root.mkdir()
    with zipfile.ZipFile(
        Path(__file__).parent / "fixtures/mesh_refinement_native/xmin.zip"
    ) as z:
        z.extractall(root)
    mesh, evidence = read_refined_mesh(root)
    window = SolidWorkbench()
    window.timer.stop()
    errors = []
    window.error = lambda e: errors.append(str(e))
    # Local face refinement applies to a generated box. Startup selects Vulcan STEP.
    window.inputs["shape"].setCurrentText("box")
    window.inputs["refine_region"].setCurrentText("xmax")
    with patch.object(window, "start_job") as launch:
        window.generate()
        assert not errors, errors
        launch.assert_called_once()
        action, r = launch.call_args.args
        assert (
            action == "mesh"
            and isinstance(r, RefinedBoxGeometry)
            and r.region == "xmax"
        )
    window.inputs["shape"].setCurrentText("cylinder")
    with patch.object(window, "start_job") as launch:
        window.generate()
        launch.assert_not_called()
    assert "box" in errors.pop()
    window.set_mesh(mesh, root)
    with patch("anvil.mesh_quality_ui.MeshQualityDialog") as dialog:
        window.inspect_mesh_quality()
        dialog.return_value.exec.assert_called_once()
        assert dialog.call_args.kwargs["evidence"] == evidence
    dialog = MeshQualityDialog(mesh, window, archive=root, evidence=evidence)
    dialog.show()
    Q.QApplication.processEvents()
    assert dialog.table.rowCount() == 25
    for key in [
        "corner_mean_ratio",
        "min_sampled_normalized_jacobian",
        "max_corner_edge_m",
        "volume_m3",
    ]:
        dialog.metric_selector.setCurrentIndex(dialog.metric_selector.findData(key))
        values = dialog.quality["fields"][key]
        assert dialog.highlighted_element == int(np.argmin(values))
        np.testing.assert_array_equal(dialog.grid.cell_data[key], values)
        dialog.table.selectRow(4)
        assert dialog.highlighted_element == int(dialog.table.item(4, 0).text())
    dialog.metric_selector.setCurrentIndex(0)
    with patch.object(
        Q.QFileDialog, "getSaveFileName", return_value=(str(output / "quality.csv"), "")
    ):
        dialog.export_csv()
    assert (output / "quality.csv").is_file()
    if Q.QApplication.platformName() != "offscreen":
        dialog.plotter.render()
        dialog.plotter.screenshot(str(output / "quality-view.png"))
    dialog.reject()
    window.close()
    assert not errors, errors


if __name__ == "__main__":
    app = Q.QApplication([])
    check(Path(sys.argv[1]))
    print("mesh quality controls passed", flush=True)
