"""Strength, cyclic damage, physical probes and printable evidence."""
import copy
import numpy as np
import pytest
pytest.importorskip("scipy")

from anvil.fitted_damage import Limits, maximum, Fatigue, accumulation
from anvil.fitted_report import html, layers
from anvil.fitted_validation import HEADER, sensor
from anvil.fitted_worker import execute
from anvil.fitted_quadratic import upgrade
from test_fitted_program import run, solved
from test_fitted_assembly import mesh
from test_fitted_solvers import zone

LIMITS = dict(name="test-ply", revision="1", source="manufactured", condition="unit test",
              xt_mpa=100., xc_mpa=20., yt_mpa=15., yc_mpa=30., s12_mpa=10.)


@pytest.mark.parametrize("stress, mode", [
    ([-20., 0., 0.], "fiber compression"), ([100., 0., 0.], "fiber tension"),
    ([0., 15., 0.], "matrix tension"), ([0., -30., 0.], "matrix compression"),
    ([0., 0., -10.], "in-plane shear")])
def test_signed_failure_modes(stress, mode):
    i, row = maximum(np.array([[0., 0., 0.], stress]), Limits(**LIMITS), 1.5)
    assert i == 1 and row["mode"] == mode
    assert row["margin"] == pytest.approx(-1/3)


def test_installed_failure(solved):
    cfg = dict(sections={"A": zone()}, limits=[LIMITS], factor=1.)
    r = run(solved, "failure", **cfg)
    rows = r["bindings"]["A"]
    assert set(rows["plies"]) == {"0"*32, "1"*32}
    assert rows["utilization"] > 0
    assert run(solved, "failure", **dict(cfg, factor=2.))["bindings"]["A"]["utilization"] == pytest.approx(
        2*rows["utilization"])
    with pytest.raises(ValueError, match="Missing"):
        run(solved, "failure", **dict(cfg, limits=[dict(LIMITS, revision="changed")]))


def history():
    return dict(member="A", material="test", source="synthetic", condition="fully reversed",
                curve=[[.01, 1.e7], [1., 1.e3]], blocks=[dict(amplitude_factor=1., cycles=10000)])


def test_fatigue_interpolation(solved):
    cfg = history()
    mat = Fatigue.model_validate(cfg)
    assert accumulation(.1, mat)["damage"] == pytest.approx(.1)
    with pytest.raises(ValueError, match="outside"):
        accumulation(.001, mat)
    with pytest.raises(ValueError, match="material"):
        run(solved, "fatigue", **dict(cfg, material="other"))
    r = run(solved, "fatigue", **dict(cfg, curve=[[1.e-10, 1.e10], [1.e3, 1.e3]]))
    assert r["damage"] > 0
    with pytest.raises(ValueError):
        Fatigue.model_validate(dict(cfg, curve=[[1., 1.e5], [2., 1.e5]]))


def test_canonical_benchmarks(solved):
    result = run(solved, "benchmark")
    for row in result.values():
        assert row["extension_mm"] == pytest.approx(.02)
        assert row["reaction_n"] == pytest.approx(-400.)
        assert row["strain_energy_j"] == pytest.approx(.004)


@pytest.mark.parametrize("quadratic", [False, True])
def test_measurement_interpolation(quadratic):
    from anvil.fitted_validation import Reading
    x, t, b = mesh()
    if quadratic:
        x, t, b = upgrade(x, t, b)
    v = dict(x=x, cells=t, u=x**2 if quadratic else x*.1)
    r = Reading(specimen="coupon", sensor="A1", member="A", x_mm=1., y_mm=2., z_mm=3.,
                axis="Y", measured_mm=0., tolerance_mm=.1)
    assert sensor(v, b[0], r) == pytest.approx(.004 if quadratic else .2)


def test_external_measurements_and_evidence(solved):
    head = ",".join(HEADER)+"\n"
    a = "G1,root,A,2,2,2,X,0.,1.\n"
    readings = dict(readings=head+a, source="<script>alert()</script>", fixture="bench")
    request = dict(solved, study="measurements", inputs=readings)
    receipt = execute(request, lambda *_: None)["program"]
    data = receipt["data"]
    assert data["results"]["within_tolerance"] == 1
    assert "A" in next(iter(layers(data).values()))
    assert "<script>" not in html(receipt)
    assert "&lt;script&gt;" in html(receipt)
    altered = copy.deepcopy(receipt)
    altered["data"]["results"]["within_tolerance"] = 0
    with pytest.raises(ValueError, match="changed"):
        html(altered)
    for bad in (head+a+a, head+a.replace("2,2,2", "9,9,9"), head, "bad\n"):
        with pytest.raises(ValueError):
            run(solved, "measurements", **dict(readings, readings=bad))


def test_case_fields_are_member_envelopes(solved):
    result = run(solved, "campaign", cases=[dict(name="one"), dict(name="two",
                 member_forces=2., acceleration=2.)])
    maps = layers(dict(study="campaign", results=result))
    assert maps["Envelope / member peak [MPa]"]["A"] == maps["Case two / member peak [MPa]"]["A"]


def test_eigenmode_overlay_is_normalized(solved):
    for key in ("modes", "buckling"):
        result = run(solved, key, count=1)
        layer = next(iter(layers(dict(study=key, results=result)).values()))
        assert max(layer.values()) == 1. and min(layer.values()) == 0.


def test_study_tab_and_case_change(tmp_path):
    import os
    import subprocess
    import sys
    if os.getenv("ANVIL_QT_TEST") != "1":
        pytest.skip("Set ANVIL_QT_TEST=1 to exercise the study controls.")
    pytest.importorskip("PySide6")
    code = """
from PySide6 import QtWidgets as Q
from types import SimpleNamespace
from anvil.fitted_campaign_ui import CaseTable
from anvil.fitted_case import digest
from anvil.fitted_program_ui import Studies
from anvil.fitted_evidence_ui import DataTable
app = Q.QApplication([])
review = dict(cards={"Skin": {}}, connector_settings=[], event_labels=["Hinge"], uses_pressure=True,
              report="a"*64, pin="b"*64)
host = SimpleNamespace(field=Q.QComboBox(), member=Q.QComboBox(), status=Q.QLabel(), review=review)
host.field.addItem("Baseline")
tab = Studies(host)
tab.reset(review)
tab.kind.setCurrentIndex(tab.kind.findData("campaign"))
table = tab.findChild(CaseTable)
assert len(table.values()) == 2
data = dict(study="campaign", report=review["report"], pin=review["pin"], results=dict(cases=[],
            envelope={"Skin": dict(stress_mpa=20., motion_mm=4.)}))
tab.accept(dict(data=data, sha256=digest(data)))
assert tab.save.isEnabled() and host.field.currentIndex() == 1
table.table.item(0, 1).setText("3")
assert not tab.record and host.field.count() == 1
assert table.values()[0]["acceleration"] == 3.
data.update(inputs={"cases": table.values()})
tab.reset(review)
tab.restore_record(dict(data=data, sha256=digest(data)))
assert tab.fields["cases"]()[0]["acceleration"] == 3. and tab.record
tab.kind.setCurrentIndex(tab.kind.findData("fatigue"))
d = tab.findChildren(DataTable)[0]
for i in range(2):
    d.table.setItem(i, 0, Q.QTableWidgetItem(str(10+10*i)))
    d.table.setItem(i, 1, Q.QTableWidgetItem(str(200-100*i)))
assert d.values() == [[10.,200.],[20.,100.]]
tab.reset(None)
assert not tab.run.isEnabled() and not tab.save.isEnabled()
"""
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                            env=dict(os.environ, QT_QPA_PLATFORM="offscreen"), timeout=120)
    assert result.returncode == 0, result.stderr


def test_startup_and_close_before_show():
    import os
    import subprocess
    import sys
    if os.getenv("ANVIL_QT_TEST") != "1":
        pytest.skip("Set ANVIL_QT_TEST=1 for the native startup check.")
    pytest.importorskip("PySide6")
    pytest.importorskip("pyvistaqt")
    code = """
import sys, time
if sys.platform == "win32":
    try:
        import gmsh
    except ImportError:
        pass
from PySide6 import QtCore, QtWidgets as Q
from anvil.solid_qt_ui import SolidWorkbench
QtCore.QCoreApplication.setAttribute(QtCore.Qt.AA_ShareOpenGLContexts)
app = Q.QApplication([])
errors = []
SolidWorkbench.error = lambda self, exc: errors.append(str(exc))
for show in (True, True, False):
    window = SolidWorkbench()
    window.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
    assert not errors and window._pending_preset, errors
    assert "vulcan-preview" not in window.plotter.actors
    if show:
        window.show()
        deadline = time.monotonic()+20
        while window._pending_preset and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(.01)
        assert not errors and "vulcan-preview" in window.plotter.actors, errors
        window.hide()
        window.show()
        app.processEvents()
        assert "vulcan-preview" in window.plotter.actors
    window.close()
    app.processEvents()
    assert not window._first_view.isActive()
"""
    result = subprocess.run([sys.executable, "-X", "faulthandler", "-c", code], capture_output=True,
                            timeout=160, text=True, env=dict(os.environ,
                            QT_QPA_PLATFORM="windows" if sys.platform == "win32" else "offscreen"))
    assert result.returncode == 0, result.stderr
