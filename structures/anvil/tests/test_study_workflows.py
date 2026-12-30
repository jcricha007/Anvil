"""Reopen thermal and harmonic reviews in fresh controls on a recovered project."""
from types import SimpleNamespace
import os

import pytest

pytest.importorskip("scipy")
from anvil import valinor_study as store
from anvil.fitted_worker import execute
from test_fitted_heat import inputs
from test_fitted_modal_test import records
from test_valinor_study import solved


@pytest.mark.skipif(os.getenv("ANVIL_QT_TEST") != "1", reason="requires desktop dependencies")
@pytest.mark.parametrize("key, settings, field", [
    ("modal_test", records(), "frequency_limit_pct"),
    ("thermal", inputs(steps=3), "step_s"),
    ("environment", inputs(steps=2, curves={}, surfaces=[
        dict(member="A", normal="-X", position_mm=0., ambient_k=290., film_w_m2k=100., emissivity=.8)]),
        "step_s"),
    ("loaded_sweep", dict(count=5, damping_ratio=.02, prestress_factor=1.,
                          excitation=[[0., 1., 0.], [50., .1, 45.]]), "prestress_factor"),
    ("pulse", dict(count=5, damping_ratio=.02, prestress_factor=1., step_s=.00001,
                   multipliers=[0., 1., 0.]), "prestress_factor"),
    ("vibration", dict(count=5, damping_ratio=.02, scale=1., frequencies_hz=[0., 10., 20.]), "scale"),
])
def test_project_study_controls(tmp_path, solved, key, settings, field):
    pytest.importorskip("PySide6")
    from PySide6 import QtWidgets as Q
    from anvil.fitted_program_ui import Studies

    app = Q.QApplication.instance() or Q.QApplication([])
    review = execute(dict(mode="review", directory=str(solved)), print)
    selected = execute(dict(**review, mode="program", study=key, inputs=settings), print)["program"]
    project = tmp_path/"example.valinor"
    index = store.save(solved, project, selected=selected)
    solved.rename(tmp_path/"moved")
    fresh = tmp_path/"reopened"
    result = store.restore(project, fresh, index["document"], index["snapshot"])
    assert result["selected"] == selected
    review = execute(dict(mode="review", directory=str(fresh)), print)
    review.update(cards={name: dict(name="test") for name in "AB"}, event_labels=[],
                  connector_settings=[dict(label="A|B", kind="adhesive", count=3)])
    host = SimpleNamespace(field=Q.QComboBox(), member=Q.QComboBox(), status=Q.QLabel(), review=review)
    host.field.addItem("Baseline")
    tab = Studies(host)
    tab.reset(review)
    tab.restore_record(result["selected"])
    assert tab.record == selected and tab.kind.currentData() == key
    assert host.field.count() > 1 and tab.save.isEnabled()
    assert {k: read() for k, read in tab.fields.items()} == settings
    tab.widgets[field].setText("2")
    assert not tab.record and not tab.save.isEnabled() and host.field.count() == 1
    tab.close()
    app.processEvents()
