"""Installed member screening, physical case identity and UI result retention."""
from copy import deepcopy
import json
import os
from types import SimpleNamespace

import pytest

pytest.importorskip("scipy")
from anvil.fitted_case import digest
from anvil.fitted_strength import Allowable, Criteria, assess, compact, replay_three, report


def parts():
    return dict(wing=dict(peak_von_mises_pa=100.e6, max_displacement_m=.001),
                frame=dict(peak_von_mises_pa=0., max_displacement_m=0.),
                rib=dict(peak_von_mises_pa=20.e6, max_displacement_m=.0007))


def levels():
    rows = []
    for i, h in enumerate([14, 12, 10]):
        members = {name: dict(part, cells=100+i*20, peak_centre_m=[.001*i, 0., 0.], peak_edge_m=.01)
                   for name, part in parts().items()}
        members["wing"]["peak_von_mises_pa"] = (98+i)*1.e6
        rows.append(dict(preview_sha256=str(i)*64, size_mm=h, cells=300+i*60, element_type="C3D4",
                         case_sha256="4"*64, refinement=None, skin_probe=None, members=members,
                         reaction=dict(force_n=[1., 0., 0.]), peak_part="wing", peak_centre_m=[0.]*3,
                         peak_von_mises_pa=(98+i)*1.e6, max_displacement_m=.001, external_work_j=1., mesh_mass_kg=1.))
    return rows


def review():
    return dict(parts=parts(), pin="2"*64, report="5"*64, case_name="Flight", directory="case",
                cards={name: dict(name="Test") for name in parts()})


def test_limits_and_mesh_are_independent():
    settings = dict(safety_factor=1.5, allowables=dict(
        wing=dict(yield_mpa=120., basis="Example"), frame=dict(yield_mpa=200., basis="Illustration")))
    data = report(review(), settings, compact(levels()))
    json.dumps(data, allow_nan=False)
    wing, frame, rib = data["members"].values()
    assert wing["margin"] == pytest.approx(-.2)
    assert wing["yield_status"] == "Over limit" and wing["mesh"]["status"] == "Stable"
    assert frame["margin"] is None and frame["yield_status"] == "Zero stress"
    assert frame["mesh"]["status"] == "Review"
    assert rib["margin"] is None and rib["yield_status"] == "No allowable"
    settings["safety_factor"] = 1.
    row = assess(parts(), settings)["wing"]
    assert row["margin"] == pytest.approx(.2) and row["mesh"] is None


@pytest.mark.parametrize("strength,source", [(0., "A"), (-1., "B"), (1., " "), (float("inf"), "C"), (True, "A")])
def test_no_implied_strength(strength, source):
    with pytest.raises(ValueError):
        Allowable(yield_mpa=strength, basis=source)


def test_unknown_member_and_invalid_factor():
    with pytest.raises(ValueError, match="outside"):
        assess(parts(), dict(allowables={"unknown": dict(yield_mpa=100., basis="A")}))
    for field in [dict(safety_factor=.99), dict(tolerance_percent=0.), dict(safety_factor=float("nan"))]:
        with pytest.raises(ValueError):
            Criteria(**field)


def test_coarse_excursion_peak_shift_and_missing_refinement():
    studies = levels()
    member = studies[0]["members"]["wing"]
    member.update(peak_von_mises_pa=30.e6, peak_centre_m=[.1, 0., 0.],
                  max_displacement_m=.0012, cells=120)
    row = assess(parts(), {}, compact(studies))["wing"]["mesh"]
    assert row["status"] == "Review"
    assert set(row["issues"]) == {"No cell increase", "Displacement change", "Stress change", "Peak moved"}
    a, b = row["changes_relative_to_finer"]
    assert a["peak_von_mises_pa"] == pytest.approx(69./99.)
    assert b["peak_von_mises_pa"] == pytest.approx(.01)
    assert a["peak_shift_m"] == pytest.approx(.099)


def test_series_rejects_different_inputs_and_wrong_order():
    mesh = levels()
    with pytest.raises(ValueError, match="three"):
        compact(mesh[:2])
    with pytest.raises(ValueError):
        compact(mesh[::-1])
    mesh[0]["case_sha256"] = "9"*64
    with pytest.raises(ValueError, match="identical loading"):
        compact(mesh)
    mesh = levels()
    mesh[2].update(size_mm=12., refinement=dict(root_mm=4., bore_mm=None))
    with pytest.raises(ValueError, match="same refinement"):
        compact(mesh)
    with pytest.raises(ValueError, match="different study"):
        report(dict(review(), pin="0"*64), {}, compact(levels()))
    wrong = deepcopy(parts())
    wrong["rib"]["peak_von_mises_pa"] += 1000.
    with pytest.raises(ValueError, match="finest"):
        assess(wrong, {}, compact(levels()))


def test_reviewed_report_must_survive_replay(tmp_path, monkeypatch):
    from anvil import fitted_verification
    record = dict(preview_sha256="2"*64)
    (tmp_path/"solution").mkdir()
    path = tmp_path/"solution/report.json"
    path.write_text(json.dumps(record))
    job = dict(directory=tmp_path, coarse=tmp_path/"a", middle=tmp_path/"b",
               pin="2"*64, report=digest(record))

    def replay(paths, **kwargs):
        path.write_text(json.dumps(dict(record, changed=True)))
        return dict(studies=levels())
    monkeypatch.setattr(fitted_verification, "series", replay)
    with pytest.raises(ValueError, match="changed"):
        replay_three(job, print)
    with pytest.raises(ValueError, match="distinct"):
        replay_three(dict(job, coarse=job["middle"]), print)


def test_member_editor_roundtrip(tmp_path, monkeypatch):
    if os.getenv("ANVIL_QT_TEST") != "1":
        pytest.skip("requires Qt")
    Q = pytest.importorskip("PySide6.QtWidgets")
    from anvil.fitted_strength_ui import StrengthPage
    app = Q.QApplication.instance() or Q.QApplication([])
    status = Q.QLabel()

    def button(title, action):
        b = Q.QPushButton(title)
        b.clicked.connect(action)
        return b

    page = StrengthPage(SimpleNamespace(status=status, button=button))
    page.reset(review())
    assert page.selected() == "wing"
    page.limit.setText("120")
    page.basis.setText("Illustration")
    page.factor.setValue(1.5)
    page.apply_limit()
    page.accept_trends(dict(review(), member_trends=compact(levels())))
    assert "Over limit" in page.detail.toPlainText()
    assert "Stable" in page.detail.toPlainText()
    path = tmp_path/"report.json"
    for key in ("getSaveFileName", "getOpenFileName"):
        monkeypatch.setattr(Q.QFileDialog, key, lambda *args: (str(path), ""))
    page.limit.setModified(True)
    page.save()
    assert not path.exists()
    page.apply_limit()
    page.save()
    saved = json.loads(path.read_bytes())
    saved["members"]["wing"]["margin"] = 99.
    path.write_text(json.dumps(saved))
    page.reset(review())
    page.restore()
    assert page.levels is None and page.rows["wing"]["margin"] == pytest.approx(-.2)
    page.reset(dict(review(), report="other"))
    page.restore()
    assert not page.limits and "this solved study" in status.text()
    page.reset()
    assert not page.isEnabled() and not page.table.rowCount()
    page.close()
    app.processEvents()
