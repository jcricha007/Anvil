"""Conservation on non-matching walls and rejection of ambiguous flight evidence."""
import numpy as np
import pytest

pytest.importorskip("scipy")
from anvil.fitted_case import Flight, Setup
from anvil.fitted_pressure import transfer
from anvil import fitted_flight as flight

X = np.array([[0., 0., 0.], [.1, 0., 0.], [0., .1, 0.], [0., 0., .02]])
CELLS = np.array([[0, 1, 2, 3]])
BODIES = [dict(name="Wing.Skin", role="skin", first=0, stop=1, start=0, end=4)]


def surface():
    return dict(format="whisper-pressure-surface", units="SI", frame="+x aft, +y right, +z up",
        normal_convention="solid_outward", marker="wing", reference_pressure_pa=100000.,
        source_run_id="sample", global_point_ids=[1, 2, 3],
        points_m=[[.01, .01, -.0002], [.01, .05, -.0002], [.05, .01, -.0002]],
        triangles=[[0, 1, 2]], absolute_pressure_pa=[100100., 100200., 100300.])


def test_linear_pressure_and_moment_in_shifted_frame():
    origin = [.04, -.05, .03]
    f, audit = transfer(surface(), X, CELLS, BODIES, origin=origin)
    assert f.sum(axis=0) == pytest.approx([0., 0., .16])
    # Closed-form first moments for a linear pressure on a triangle.
    sites = np.asarray(surface()["points_m"])
    nodal = np.array([700., 800., 900.])*.0008/12
    resultant = ((sites-origin)*nodal[:, None]).sum(axis=0)
    assert np.cross(X-origin, f).sum(axis=0) == pytest.approx(np.cross(resultant, [0., 0., 1.]))
    assert max(audit["relative_errors"].values()) < 1.e-12
    assert audit["max_gap_m"] == pytest.approx(.0002)
    assert audit["coverage"]["Wing.Skin"]["points"] == 3


@pytest.mark.parametrize("change", ["axes", "normals", "gap", "target", "duplicate", "pressure", "frame"])
def test_unmapped_or_incompatible_evidence(change):
    s, kwargs = surface(), {}
    if change == "axes":
        s["points_m"][0][0] += 1.
    if change == "normals":
        s["triangles"] = [[0, 2, 1]]
    if change == "gap":
        kwargs["gap"] = .0001
    if change == "target":
        kwargs["targets"] = ["Inside"]
    if change == "duplicate":
        s["triangles"] *= 2
    if change == "pressure":
        s["absolute_pressure_pa"][1] = np.nan
    if change == "frame":
        s["frame"] = "body"
    with pytest.raises(ValueError):
        transfer(s, X, CELLS, BODIES, **kwargs)


def test_multiple_markers_and_body_load_superposition(tmp_path, monkeypatch):
    options = Setup(reviewed_step_sha256="7"*64, supports=[dict(part="A")],
                    flight=dict(markers=["wing", "control"], reference_pa=100000.))
    wall = surface()
    control = dict(wall, marker="control", global_point_ids=[4, 5, 6],
                   points_m=[[.06, .01, -.0002], [.06, .03, -.0002], [.08, .01, -.0002]])
    f = np.full((4, 3), -2.)
    monkeypatch.setattr(flight, "packets", lambda *args: iter((wall, control)))
    out, reports = flight.combined(tmp_path, options, X, CELLS, BODIES, f)
    assert len(reports) == 2
    assert out.sum(axis=0) == pytest.approx([-8., -8., -7.8])
    control["global_point_ids"] = [3, 1, 2]
    with pytest.raises(ValueError, match="double-count"):
        flight.combined(tmp_path, options, X, CELLS, BODIES, f)


def test_evidence_binding(monkeypatch, tmp_path):
    p = Flight(markers=["wing"], reference_pa=100000.)
    monkeypatch.setattr(flight, "capture_pressure", lambda *args: dict(surface(), reference_pressure_pa=1.))
    with pytest.raises(ValueError, match="opposing"):
        flight.capture(tmp_path, tmp_path, p)
    with pytest.raises(ValueError, match="distinct"):
        Flight(markers=["wing", "wing"], reference_pa=100000.)


def test_uncovered_target_refused(tmp_path, monkeypatch):
    cfg = Setup(reviewed_step_sha256="8"*64, supports=[dict(part="A")],
                flight=dict(markers=["wing"], reference_pa=100000.))
    monkeypatch.setattr(flight, "packets", lambda *args: iter([surface()]))
    bodies = [*BODIES, dict(name="Tail.Skin", role="skin", first=1, stop=2, start=4, end=8)]
    x = np.vstack((X, X+1.))
    t = np.vstack((CELLS, CELLS+4))
    with pytest.raises(ValueError, match="No pressure coverage"):
        flight.combined(tmp_path, cfg, x, t, bodies, np.zeros_like(x))

@pytest.mark.parametrize("equipment_kg", [0., .015])
@pytest.mark.parametrize("order", ["C3D4", "C3D10"])
def test_retained_flight_preview_solve_and_replay(tmp_path, monkeypatch, equipment_kg, order):
    """Exercise the actual WHISPER receipt and pressure reader with a manufactured field."""
    import json
    pytest.importorskip("whisper.pressure_exchange")
    import test_pressure_exchange as producer
    from test_fitted_assembly import fixture, mesh
    from anvil import fitted_study as study

    # Scale the producer's wall to the 10 mm square corner of the second member.
    raw = producer.MESH.replace(b"1 0 0 1\n", b"0.01 0 0 1\n").replace(
        b"0 1 0 2\n", b"0 0.01 0 2\n")
    monkeypatch.setattr(producer, "MESH", raw)
    run = producer.source(tmp_path, surface_csv=(
        "Global_Index,x,y,z,Pressure\n0,0,0,0,101325\n1,.01,0,0,101325\n2,0,.01,0,101325\n"))
    kit = tmp_path/"kit"
    point = dict(kg=equipment_kg, cg_mm=[7, 8, 9]) if equipment_kg else None
    settings = fixture(kit, other=point).model_dump(mode="json")
    if point:
        mount = dict(part="B", centre_mm=[0, 0, 0], radius_mm=11.)
        settings["equipment"] = dict(mounts={"Other installed mass": mount})
    settings.update(supports=[dict(part="A")], frame=[1., 0., 2.], element_type=order,
                    flight=dict(markers=["interface"], reference_pa=100325., targets=["B"]))
    monkeypatch.setattr(study, "generate", mesh)
    path, pin = study.prepare(kit, settings, tmp_path/"studies", pressure_source=run)
    value = study.study(path, solve_pin=pin, include_operators=True)
    audit = value["preview"]["data"]["audit"]
    assert audit["sources"]["whisper"][0]["source"]["force_n"] == pytest.approx([0., 0., -.05])
    rows = audit["sources"]["load_budget"]["rows"]
    assert rows[-1]["label"] == "WHISPER / interface"
    assert rows[-1]["force_n"] == pytest.approx([0., 0., -.05])
    if point:
        assert rows[-2]["label"] == "Equipment / Other installed mass"
        assert rows[-2]["force_n"] == pytest.approx([-.015, 0., -.015*11.80665])
    for key in ("force_n", "moment_nm"):
        assert np.sum([row[key] for row in rows], axis=0) == pytest.approx(audit["total"][key])
    mass = 1200.*2.*1.e-6/6.+equipment_kg
    assert value["report"]["reaction"]["force_n"] == pytest.approx([mass, 0., .05+mass*11.80665])
    assert study.study(path)["report"] == value["report"]
    from anvil.fitted_pressure_review import run as audit_loads
    from anvil.fitted_report import layers
    review = audit_loads(value, {}, lambda _: None)
    assert review["pressure"]["reaction"]["force_n"] == pytest.approx([0., 0., .05], abs=1.e-10)
    assert review["mechanical"]["reaction"]["force_n"] == pytest.approx([mass, 0., mass*11.80665], abs=1.e-10)
    assert max(review["relative_errors"].values()) < 1.e-8
    assert len(layers(dict(study="pressure_balance", results=review))) == 3
    with pytest.raises(ValueError, match="superposition"):
        audit_loads(dict(value, u=-value["u"]), {}, lambda _: None)
    from anvil.fitted_sensitivity import pressure_trial
    with pytest.raises(ValueError, match="different pressure"):
        pressure_trial(value, run)
    second = tmp_path/"alternative"
    second.mkdir()
    new_run = producer.source(second, surface_csv=(
        "Global_Index,x,y,z,Pressure\n0,0,0,0,102325\n1,.01,0,0,102325\n2,0,.01,0,102325\n"))
    trial = pressure_trial(value, new_run)
    assert trial["reaction"]["force_n"] == pytest.approx([mass, 0., .1+mass*11.80665])
    assert trial["cells_sha256"] == value["preview"]["data"]["cells"]
    assert study.study(path)["report"] == value["report"]
    packet = path/"pressure"/"pressure.json"
    field = json.loads(packet.read_bytes())
    field["absolute_pressure_pa"][0] += .5
    packet.write_text(json.dumps(field), encoding="utf-8")
    with pytest.raises(ValueError, match="does not replay"):
        study.study(path)


def test_compare_requires_the_same_pressure_evidence():
    from anvil.fitted_worker import compare

    def example(size, pin):
        audit = dict(tetrahedra=100-size, sources=dict(whisper=[dict(packet_sha256=pin)]))
        data = dict(setup=dict(size_mm=size), audit=audit)
        part = dict(peak_von_mises_pa=1000., max_displacement_m=.1)
        return dict(preview=dict(data=data), report=dict(parts=dict(body=part)))

    coarse = example(14, "a"*64)
    assert compare(coarse, example(10, "a"*64))["cells"] == [86, 90]
    with pytest.raises(ValueError, match="load case"):
        compare(coarse, example(10, "b"*64))
