"""Real review widgets/VTK actors and thermal job identity/cancellation routing."""

from pathlib import Path
import json
import sys
from unittest.mock import patch
import numpy as np
from PySide6 import QtWidgets as Q
from anvil.thermal_solid_review import ThermalSolidReview
from anvil.thermal_solid_review_ui import ThermalSolidReviewDialog
from anvil.thermal_solids import SolidThermalCase
from anvil.io import case_digest

FIXTURE=Path(__file__).parent/"fixtures/thermal_solid_native/composite"


def review(output,spatial=False):
    before={p.relative_to(FIXTURE):p.read_bytes() for p in FIXTURE.rglob("*") if p.is_file()}
    with patch("anvil.thermal_solid_native.solve_thermal_solid",side_effect=AssertionError("Review must not solve")):
        snapshot=ThermalSolidReview(FIXTURE)
        dialog=ThermalSolidReviewDialog(snapshot)
        dialog.show();Q.QApplication.processEvents()
        assert dialog.bodies.rowCount()==2 and dialog.interfaces.rowCount()==1 and dialog.boundaries.rowCount()==2
        assert dialog.bodies.editTriggers()==Q.QAbstractItemView.EditTrigger.NoEditTriggers
        dialog.bodies.setCurrentCell(1,0)
        assert "right" in dialog.body_detail.toPlainText() and "7.272727" in dialog.body_detail.toPlainText()
        assert dialog.interfaces.item(0,3).text().startswith("-7.272727")
        assert dialog.interfaces.item(0,4).text().startswith("7.272727")
        assert dialog.grab().save(str(output/"thermal-review.png"))
        with patch.object(Q.QFileDialog,"getExistingDirectory",return_value=""),patch.object(snapshot,"export_csv") as export:
            dialog.export_csv();export.assert_not_called()
        with patch.object(Q.QFileDialog,"getExistingDirectory",return_value=str(output)),patch.object(snapshot,"export_csv",side_effect=ValueError("changed")),patch.object(Q.QMessageBox,"critical") as error:
            dialog.export_csv();assert "changed" in error.call_args.args[2]
        with patch.object(Q.QFileDialog,"getSaveFileName",return_value=("","")),patch.object(snapshot,"export_vtu") as export:
            dialog.export_vtu();export.assert_not_called()
        if spatial:
            dialog.tabs.setCurrentWidget(dialog.spatial_tab);dialog.create_spatial();Q.QApplication.processEvents()
            panel=dialog.spatial
            assert panel is not None
            d=snapshot.spatial_data()
            np.testing.assert_array_equal(panel.plotter.actors["field"].mapper.dataset["temperature_k"],d["temperature_k"])
            # Preserve both the real 100 K gradient and small resolved gradients.
            lut=panel.plotter.actors["field"].mapper.lookup_table
            assert lut.map_value(float(d["temperature_k"].min()))!=lut.map_value(float(d["temperature_k"].max()))
            for values, uniform in [(np.zeros_like(d["temperature_k"]), True),
                                    (np.linspace(350-1e-8,350,len(d["temperature_k"])), True),
                                    (np.linspace(350-1e-4,350,len(d["temperature_k"])), False)]:
                # Synthetic display inputs only; the checked snapshot is untouched.
                with patch.object(panel,"data",dict(d,temperature_k=values)):
                    panel.redraw()
                    actor=panel.plotter.actors["field"]
                    np.testing.assert_array_equal(actor.mapper.dataset["temperature_k"],values)
                    lut=actor.mapper.lookup_table
                    assert (lut.map_value(float(values.min()))==lut.map_value(float(values.max())))==uniform
                    assert ("Uniform at display precision" in panel.notice.text())==uniform
                    bar=panel.plotter.scalar_bars["Temperature [K]"]
                    assert bar.GetTitleTextProperty().GetColor()==(1.,1.,1.)
                    assert bar.GetLabelTextProperty().GetColor()==(1.,1.,1.)
                    if not uniform:
                        fmt=bar.GetLabelFormat()
                        assert fmt % values.min()!=fmt % values.max()
            panel.redraw()
            np.testing.assert_array_equal(snapshot.spatial_data()["temperature_k"],d["temperature_k"])
            panel.field.setCurrentIndex(1)
            np.testing.assert_array_equal(panel.plotter.actors["field"].mapper.dataset.cell_data["body_index"],d["body_index"])
            panel.field.setCurrentIndex(2);panel.interface.setCurrentIndex(1)
            np.testing.assert_allclose(panel.plotter.actors["field"].mapper.dataset["ip_heat_flux_magnitude_w_m2"],np.linalg.norm(d["ip_heat_flux_w_m2"],axis=2).ravel())
            np.testing.assert_allclose(panel.plotter.actors["interface"].mapper.dataset.points,d["nodes"][d["interface_nodes"][0]])
            panel.element.setValue(snapshot.element_count-1);panel.gauss.setValue(4)
            assert f"element {snapshot.element_count-1}, Gauss point 4" in panel.probe.toPlainText()
            assert "right" in panel.probe.toPlainText() and "Recovered heat flux" in panel.probe.toPlainText()
            panel.interface.setCurrentIndex(0);assert "interface" not in panel.plotter.actors
            panel.fit()
        else:
            assert "pyvista" not in sys.modules
            with patch.dict(sys.modules,{"anvil.thermal_solid_spatial_ui":None}),patch.object(Q.QMessageBox,"critical") as error:
                dialog.create_spatial();error.assert_called_once();assert dialog.spatial is None
        dialog.reject();assert not dialog.isVisible()
        if spatial:assert panel._closed
    assert before=={p.relative_to(FIXTURE):p.read_bytes() for p in FIXTURE.rglob("*") if p.is_file()}


def workbench(output):
    from anvil import solid_qt_ui,thermal_solid_native,thermal_solid_meshing
    from anvil.assemblies import BondedAssemblyCase
    from anvil.mystran_native import NativeCheckError
    window=solid_qt_ui.SolidWorkbench();window.timer.stop()
    mechanical=BondedAssemblyCase.model_validate_json((FIXTURE.parents[1]/"assembly_native/two_material/request.json").read_text()).mechanical_case()
    window.set_mesh(mechanical.mesh);window.case=mechanical;window.show()
    before=case_digest(window.active_case())
    window.inputs["executable"].setText("must-not-use-calculix")
    window.thermal_executable="chosen-elmer"
    case=SolidThermalCase.model_validate_json((FIXTURE/"request.json").read_text())
    bar=output/"bar.json";bar.write_text(json.dumps(case.mesh.provenance["recipe"]))
    targets=[]
    with patch.object(Q.QFileDialog,"getOpenFileName",return_value=("","")),patch.object(window,"start_job") as start:
        window.run_thermal_solid_ui();start.assert_not_called()
    for file,action,module,function in [(FIXTURE/"request.json","thermal-solid",thermal_solid_native,"solve_thermal_solid"),
                                       (bar,"thermal-bar",thermal_solid_meshing,"run_thermal_bar")]:
        with patch.object(Q.QFileDialog,"getOpenFileName",return_value=(str(file),"")),patch.object(solid_qt_ui,"start_background",side_effect=targets.append),patch.object(module,function,return_value=FIXTURE) as run,patch("anvil.thermal_solid_review_ui.ThermalSolidReviewDialog") as dialog:
            window.run_thermal_solid_ui()
            assert window.busy and window.job_action==action and window.cancel_mesh_button.isEnabled()
            window.run_thermal_solid_ui();assert len(targets)==1
            targets.pop()()
            assert run.call_args.kwargs["executable"]=="chosen-elmer"
            assert run.call_args.kwargs["cancel_event"] is window.mesh_cancel
            window.poll();assert not window.busy
            dialog.return_value.exec.assert_called_once();assert case_digest(window.active_case())==before
            dialog.reset_mock();window.run_thermal_solid_ui();targets.pop()();window.cancel_mesh();window.poll()
            dialog.assert_not_called();assert "Cancellation requested" in window.statusBar().currentMessage()
    with patch.object(Q.QFileDialog,"getExistingDirectory",return_value=str(FIXTURE)),patch("anvil.thermal_solid_review_ui.ThermalSolidReviewDialog") as dialog:
        window.open_thermal_solid_ui();dialog.return_value.exec.assert_called_once()
        assert case_digest(window.active_case())==before
    with patch.object(Q.QFileDialog,"getOpenFileName",return_value=(str(bar),"")),patch.object(solid_qt_ui,"start_background",side_effect=targets.append),patch.object(thermal_solid_meshing,"run_thermal_bar",side_effect=NativeCheckError("cancelled",output)),patch.object(window,"error") as error:
        window.run_thermal_solid_ui();window.cancel_mesh();targets.pop()();window.poll()
        error.assert_called_once();assert case_digest(window.active_case())==before
        window.run_thermal_solid_ui();event=window.mesh_cancel
        assert not window.close() and event.is_set() and window._closing
        targets.pop()();window.poll();assert not window.isVisible()


if __name__=="__main__":
    app=Q.QApplication.instance() or Q.QApplication([])
    output,mode=Path(sys.argv[1]),sys.argv[2]
    if mode=="workbench":workbench(output)
    else:review(output,spatial=mode=="spatial")
    print(f"thermal solid {mode} checks passed")
