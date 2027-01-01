"""Separate governing quantities and reject mixed or stale inputs."""
import pytest

pytest.importorskip("whisper.pressure_exchange")
from anvil.fitted_case import digest
from anvil.fitted_flights import compare, Plan
from test_whisper_guard import installation


def test_installed_envelope(tmp_path, monkeypatch):
    a = installation(tmp_path/"a", monkeypatch)
    b = installation(tmp_path/"b", monkeypatch, multiplier=2)
    cases = [dict(directory=str(v["root"]), preview_sha256=v["preview"]["sha256"], label=k,
                  condition="manufactured "+k) for k, v in (("A", a), ("B", b))]
    report = compare(dict(mode="envelope", cases=cases), tmp_path)
    assert digest(report["data"]) == report["sha256"]
    one, two = report["data"]["cases"]
    assert two["pressure"]["applied"]["force_n"][0] == pytest.approx(2*one["pressure"]["applied"]["force_n"][0])
    assert report["data"]["governing"]["A"]["peak_pa"]["value"] == pytest.approx(
        max(a["report"]["parts"]["A"]["peak_von_mises_pa"], b["report"]["parts"]["A"]["peak_von_mises_pa"]))
    assert not report["data"]["flight_qualified"]
    with pytest.raises(ValueError, match="pin"):
        compare(dict(mode="envelope", cases=[cases[0], dict(cases[1], preview_sha256="b"*64)]), tmp_path)
    same_condition = [cases[0], dict(cases[1], condition=cases[0]["condition"])]
    with pytest.raises(ValueError, match="Duplicate"):
        compare(dict(mode="fluid", cases=same_condition), tmp_path)
    with pytest.raises(ValueError, match="Mixed"):
        compare(dict(mode="structure", cases=same_condition), tmp_path)


def test_cannot_combine_or_relabel():
    first = dict(label="A", directory="x", preview_sha256="a"*64, condition="one")
    second = dict(first, label="B", directory="y", preview_sha256="b"*64)
    for mode, other in (("envelope", second), ("structure", dict(second, condition="two")),
                        ("fluid", dict(second, label="a"))):
        with pytest.raises(ValueError):
            Plan.model_validate(dict(mode=mode, cases=[first, other]))


def test_independent_mesh_axes_and_signed_return(tmp_path, monkeypatch):
    """Hold the linear field fixed while increasing either the structural or wall resolution."""
    from anvil import fitted_feedback, fitted_study, wing_fixture, wing_reference
    import test_pressure_exchange as producer
    from test_wing_pressure import CAP
    fine = CAP.replace(b"NELEM= 2\n10 0 1 2 4 0\n10 0 2 3 4 1\nNPOIN= 5",
                       b"NELEM= 4\n10 0 1 5 4 0\n10 1 2 5 4 1\n10 2 3 5 4 2\n10 3 0 5 4 3\nNPOIN= 6")
    fine = fine.replace(b"NMARK= 2", b"0 .007 .004 5\nNMARK= 2")
    fine = fine.replace(b"MARKER_ELEMS= 2\n5 0 2 1\n5 0 3 2",
                        b"MARKER_ELEMS= 4\n5 0 5 1\n5 1 5 2\n5 2 5 3\n5 3 5 0")
    kits = tmp_path/"kit"
    pin = wing_fixture.kit(kits)
    monkeypatch.setattr(fitted_study, "generate", wing_fixture.mesh)
    csv = ("Global_Index,x,y,z,Pressure\n0,-.004,0,.004,100325\n1,.004,0,.004,100325\n"
           "2,.004,.014,.004,99325\n3,-.004,.014,.004,99325\n")
    runs = []
    for i, grid in enumerate((CAP, fine)):
        folder = tmp_path/f"mesh{i}"
        folder.mkdir()
        monkeypatch.setattr(producer, "MESH", grid)
        runs.append(producer.source(folder, surface_csv=csv+("5,0,.007,.004,99825\n" if i else "")))
    cases = []
    for i, (level, source) in enumerate(((1, runs[0]), (2, runs[0]), (1, runs[1]))):
        settings = wing_reference.reference(pin, "shear", "C3D4", level)
        settings.update(flight=dict(markers=["interface"], reference_pa=101325., targets=["Skin"]))
        path, preview = fitted_study.prepare(kits, settings, tmp_path/f"c{i}", pressure_source=source)
        view = fitted_study.study(path, solve_pin=preview, include_operators=True)
        cases.append(dict(directory=str(path), preview_sha256=preview, label=f"mesh{i}", condition="suction"))
    for mode, j in (("structure", 1), ("fluid", 2)):
        result = compare(dict(mode=mode, cases=[cases[0], cases[j]]), tmp_path)
        for row in result["data"]["cases"]:
            assert row["pressure"]["applied"]["force_n"] == pytest.approx([0., 0., .168], abs=1.e-9)
            assert row["pressure"]["applied"]["moment_nm"][0] == pytest.approx(.0013066666667)
    trial = fitted_feedback.run(view, dict(slope_pa_m=0., length_mm=14., relaxation=1., max_iterations=3), print)
    assert trial["max_change_mm"] < 1.e-9
