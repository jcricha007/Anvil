"""Public ANVIL side of the optional linked pressure workflow."""
import os
from types import SimpleNamespace

import pytest

from anvil.fitted_bridge import current_pressure, remember
from anvil.fitted_handoff import fingerprint


def linked(tmp_path):
    step = tmp_path/"active.step"
    step.write_bytes(b"assembly")
    job = tmp_path/"flight"
    job.mkdir()
    (job/"execution.json").write_bytes(b"first")
    source = dict(id="job-1", revision="r1", domains=dict(geometry="wing"), evidence=str(job))
    mesh = object()
    fields = dict(step=str(step), units="mm")
    w = SimpleNamespace(mesh=mesh, geometry_dirty=False, _skyfall_linked_mesh=mesh,
                        _skyfall_source_path=str(step), value=fields.get)
    w._skyfall_pressure_dialog = SimpleNamespace(installed_pressure_link=remember(w, source),
                                                  captured_source=lambda: source)
    return w, source, step, fields


@pytest.mark.parametrize("change", ["step", "companion", "mesh", "dirty", "units", "manual", "receipt",
                                    "run", "design", "discard"])
def test_validate_every_use(tmp_path, change):
    w, source, step, fields = linked(tmp_path)
    link = fingerprint(step)
    actual = current_pressure(w, link)
    assert actual["id"] == source["id"] and "installed_evidence_sha256" not in source
    if change == "step":
        step.write_bytes(b"replaced")
    if change == "companion":
        (tmp_path/"active.step.anvil.zip").write_bytes(b"changed")
    if change == "mesh":
        w.mesh = w._skyfall_linked_mesh = object()
    if change == "dirty":
        w.geometry_dirty = True
    if change == "units":
        fields["units"] = "m"
    if change == "manual":
        w._skyfall_pressure_dialog.captured_source = lambda: None
    if change == "receipt":
        (tmp_path/"flight"/"execution.json").write_bytes(b"other")
    if change == "run":
        source["id"] = "job-2"
    if change == "design":
        source["domains"]["geometry"] = "new"
    if change == "discard":
        w._skyfall_pressure_dialog = None
    with pytest.raises(ValueError):
        current_pressure(w, link)


def test_no_host_or_unpaired_local_source(tmp_path):
    with pytest.raises(ValueError, match="VALINOR"):
        current_pressure(object(), None)
    w, source, step, fields = linked(tmp_path)
    assert remember(w, dict(source, evidence="relative")) is None
    assert remember(w, dict(source, evidence=str(tmp_path))) is None
    with pytest.raises(ValueError):
        current_pressure(w, None)
    w._skyfall_design_bridge = SimpleNamespace(_pressure_candidate=lambda: source)
    assert current_pressure(w, fingerprint(step)) == source


@pytest.mark.skipif(os.getenv("ANVIL_QT_TEST") != "1", reason="requires desktop dependencies")
def test_dialog_capture_to_installed_selection(tmp_path):
    from PySide6 import QtWidgets as Q
    from anvil.pressure_workflow_ui import PressureStudyDialog
    from anvil.fitted_ui import InstalledDialog
    from anvil.fitted_program_ui import definitions

    app = Q.QApplication.instance() or Q.QApplication([])
    state, source, step, fields = linked(tmp_path)
    window = Q.QWidget()
    window.__dict__.update(vars(state))
    dialog = PressureStudyDialog.__new__(PressureStudyDialog)
    Q.QDialog.__init__(dialog, window)
    dialog.fields = {"source": Q.QLineEdit(source["evidence"])}
    dialog.source_note = Q.QLabel()
    dialog.pressure_source = source
    window._skyfall_pressure_dialog = dialog
    target = SimpleNamespace(parent=lambda: window, inherited=fingerprint(step), fields={"source": Q.QLineEdit()},
                             pressure=Q.QCheckBox(), pressure_note=Q.QLabel(), status=Q.QLabel(), invalidate=lambda: None)
    InstalledDialog.use_current(target)
    assert target.pressure.isChecked(), target.status.text()
    assert target.fields["source"].text() == source["evidence"]
    assert target.linked_pressure["id"] == source["id"]
    dialog.fields["source"].setText(str(tmp_path))
    with pytest.raises(ValueError):
        current_pressure(window, target.inherited)
    opts = dict(connector_settings=[], cards={})
    assert "pressure_balance" not in definitions(opts)
    assert "pressure_balance" in definitions(dict(opts, uses_pressure=True))
    assert "pressure_balance" not in definitions(dict(opts, uses_pressure=True, free_flight=True))
    window.close()
    app.processEvents()
