"""Real coupled review fields, probes, export refusals and cancellable routing."""

from pathlib import Path
from unittest.mock import patch
import sys
import numpy as np
from PySide6 import QtWidgets as Q
from anvil.thermoelastic_review import ThermoelasticReview
from anvil.thermoelastic_review_ui import ThermoelasticReviewDialog
from anvil.thermoelastic_solids import ThermoelasticCase
from anvil.io import case_digest

FIXTURE=Path(__file__).parent/"fixtures/thermoelastic_native/composite"


def review(output,spatial=False):
    snapshot=ThermoelasticReview(FIXTURE)
    with patch("anvil.thermoelastic_solids.solve_thermoelastic",side_effect=AssertionError("Review cannot solve")):
        dialog=ThermoelasticReviewDialog(snapshot);dialog.show();Q.QApplication.processEvents()
        assert dialog.bodies.rowCount()==2 and dialog.bonds.rowCount()==1
        assert "Stress-free reference" in dialog.body_detail.toPlainText()
        assert "error / limit" in dialog.tabs.widget(3).toPlainText()
        assert snapshot._case.thermal_request_sha256 in dialog.tabs.widget(5).toPlainText()
        assert dialog.bodies.editTriggers()==Q.QAbstractItemView.EditTrigger.NoEditTriggers
        assert dialog.grab().save(str(output/"thermoelastic-review.png"))
        with patch.object(Q.QFileDialog,"getExistingDirectory",return_value=""),patch.object(snapshot,"export_csv") as export:
            dialog.export_csv();export.assert_not_called()
        with patch.object(Q.QFileDialog,"getExistingDirectory",return_value=str(output)),patch.object(snapshot,"export_csv",side_effect=ValueError("changed")),patch.object(Q.QMessageBox,"critical") as error:
            dialog.export_csv();assert "changed" in error.call_args.args[2]
        with patch.object(Q.QFileDialog,"getSaveFileName",return_value=("","")),patch.object(snapshot,"export_vtu") as export:
            dialog.export_vtu();export.assert_not_called()
        if spatial:
            dialog.tabs.setCurrentWidget(dialog.spatial_tab);dialog.create_spatial();Q.QApplication.processEvents()
            panel=dialog.spatial;assert panel is not None
            panel.field.setCurrentIndex(panel.field.findData("temperature_k"))
            original=panel.plotter.actors["field"].mapper.dataset["temperature_k"].copy()
            # Native roundoff (~1e-8 K) must not become a rainbow gradient.
            lut=panel.plotter.actors["field"].mapper.lookup_table
            assert len({lut.map_value(float(t)) for t in original})==1
            assert "Uniform at display precision: 350 K" in panel.notice.text()
            assert "ΔT =" in panel.notice.text()
            bar=panel.plotter.scalar_bars["Transferred temperature [K]"]
            assert not bar.GetDrawTickLabels() and lut.GetNumberOfAnnotatedValues()==1
            assert bar.GetTitleTextProperty().GetColor()==(1.,1.,1.)
            assert bar.GetAnnotationTextProperty().GetColor()==(1.,1.,1.)
            assert dialog.grab().save(str(output/"thermoelastic-uniform-temperature.png"))
            panel.scale.setValue(100)
            np.testing.assert_array_equal(original,panel.plotter.actors["field"].mapper.dataset["temperature_k"])
            lut=panel.plotter.actors["field"].mapper.lookup_table
            assert len({lut.map_value(float(t)) for t in original})==1
            panel.field.setCurrentIndex(panel.field.findData("ip_von_mises_pa"))
            np.testing.assert_allclose(panel.plotter.actors["field"].mapper.dataset["ip_von_mises_pa"],snapshot.spatial_data()["ip_von_mises_pa"].ravel())
            panel.bond.setCurrentIndex(1)
            data=snapshot.spatial_data(100)
            np.testing.assert_allclose(panel.plotter.actors["bond"].mapper.dataset.points,data["node_display_m"][data["bond_nodes"][0]])
            panel.element.setValue(snapshot.element_count-1);panel.gauss.setValue(4)
            assert "Transferred temperature" in panel.probe.toPlainText() and "Elastic strain" in panel.probe.toPlainText()
            panel.fit()
        else:assert "pyvista" not in sys.modules
        dialog.reject()
        if spatial:assert panel._closed


def workbench(output):
    from anvil import solid_qt_ui,thermoelastic_solids
    from anvil.mystran_native import NativeCheckError
    case=ThermoelasticCase.model_validate_json((FIXTURE/"request.json").read_text())
    window=solid_qt_ui.SolidWorkbench();window.timer.stop()
    window.set_mesh(case.mesh);window.case=case.mechanical_case();window.show()
    before=case_digest(window.active_case());window.inputs["executable"].setText("chosen-ccx")
    targets=[]
    with patch.object(Q.QFileDialog,"getOpenFileName",return_value=("","")),patch.object(window,"start_job") as start:
        window.run_thermoelastic_ui();start.assert_not_called()
    with patch.object(Q.QFileDialog,"getOpenFileName",return_value=(str(FIXTURE/"request.json"),"")),patch.object(Q.QFileDialog,"getExistingDirectory",return_value=""),patch.object(window,"start_job") as start:
        window.run_thermoelastic_ui();start.assert_not_called()
    with patch.object(Q.QFileDialog,"getOpenFileName",return_value=(str(FIXTURE/"request.json"),"")),patch.object(Q.QFileDialog,"getExistingDirectory",return_value="selected-thermal"),patch.object(solid_qt_ui,"start_background",side_effect=targets.append),patch.object(thermoelastic_solids,"solve_thermoelastic",return_value=FIXTURE) as solve,patch("anvil.thermoelastic_review_ui.ThermoelasticReviewDialog") as dialog:
        window.run_thermoelastic_ui();assert window.busy and window.cancel_mesh_button.isEnabled()
        window.run_thermoelastic_ui();assert len(targets)==1
        targets.pop()();assert solve.call_args.args[1]=="selected-thermal"
        assert solve.call_args.kwargs["executable"]=="chosen-ccx" and solve.call_args.kwargs["cancel_event"] is window.mesh_cancel
        window.poll();dialog.return_value.exec.assert_called_once();assert case_digest(window.active_case())==before
        dialog.reset_mock();window.run_thermoelastic_ui();targets.pop()();window.cancel_mesh();window.poll()
        dialog.assert_not_called();assert "Cancellation requested" in window.statusBar().currentMessage()
    with patch.object(Q.QFileDialog,"getExistingDirectory",return_value=str(FIXTURE)),patch("anvil.thermoelastic_review_ui.ThermoelasticReviewDialog") as dialog:
        window.open_thermoelastic_ui();dialog.return_value.exec.assert_called_once()
    with patch.object(Q.QFileDialog,"getOpenFileName",return_value=(str(FIXTURE/"request.json"),"")),patch.object(Q.QFileDialog,"getExistingDirectory",return_value="selected-thermal"),patch.object(solid_qt_ui,"start_background",side_effect=targets.append),patch.object(thermoelastic_solids,"solve_thermoelastic",side_effect=NativeCheckError("cancelled",output)),patch.object(window,"error") as error:
        window.run_thermoelastic_ui();window.cancel_mesh();targets.pop()();window.poll();error.assert_called_once()
        assert case_digest(window.active_case())==before
        window.run_thermoelastic_ui();event=window.mesh_cancel
        assert not window.close() and event.is_set() and window._closing
        targets.pop()();window.poll();assert not window.isVisible()


if __name__=="__main__":
    app=Q.QApplication.instance() or Q.QApplication([])
    output,mode=Path(sys.argv[1]),sys.argv[2]
    if mode=="workbench":workbench(output)
    else:review(output,spatial=mode=="spatial")
    print("thermoelastic",mode,"checks passed")
