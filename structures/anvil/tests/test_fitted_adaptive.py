"""Local refinement and fixed-location checks for installed members."""
import json
import os
from pathlib import Path
from base64 import b64encode
from hashlib import sha256
from threading import Event

import numpy as np
import pytest

pytest.importorskip("scipy")
from anvil.fitted_adaptive import Focus, add_focus, describe, diagnose, sample
from anvil.fitted_case import digest
from anvil.fitted_quadratic import upgrade
from anvil.fitted_verification import refinement_step
from test_fitted_assembly import fixture, mesh


@pytest.mark.parametrize("quadratic", [False, True])
def test_fixed_point_and_region(quadratic):
    x, t, bodies = mesh()
    if quadratic:
        x, t, bodies = upgrade(x, t, bodies)
    focus = Focus(part="A", centre_mm=[2., 2., 2.], radius_mm=4., target_mm=1.)
    u = x**2 if quadratic else x*.3
    view = dict(x=x, cells=t, u=u, stress=np.array([8., 100.]), preview=dict(data=dict(bodies=bodies)))
    row = sample(view, focus)
    assert row["point_displacement_m"] == pytest.approx([4.e-6 if quadratic else .0006]*3)
    assert row["rms_pa"] == row["peak_pa"] == 8.
    assert row["volume_m3"] == pytest.approx(1.e-6/6)
    with pytest.raises(ValueError, match="outside|left"):
        sample(view, Focus(part="A", centre_mm=[4., 4., 4.], radius_mm=8., target_mm=1.))


def test_no_moving_peak_or_coarsening():
    base = dict(size_mm=5.)
    f = dict(part="A", centre_mm=[0., 0., 0.], radius_mm=3., target_mm=1.)
    mid = dict(base, focus=f)
    assert refinement_step(base, mid) == "peak"
    for change in (dict(part="B"), dict(centre_mm=[1., 0., 0.]), dict(radius_mm=4.), dict(target_mm=2.)):
        with pytest.raises(ValueError, match="peak"):
            refinement_step(mid, dict(base, focus=dict(f, target_mm=.8) | change))
    with pytest.raises(ValueError, match="stock"):
        add_focus({}, Focus(**f), [dict(name="A", role="spar")], 5.)
    with pytest.raises(ValueError, match="radius"):
        add_focus({}, Focus(**dict(f, radius_mm=100.)), [dict(name="A", role="skin")], 5.)


def test_singularity_indicator_and_resolution_warning():
    rows = [dict(region_cells=10+i, volume_m3=1., median_edge_mm=4.-i,
                 rms_pa=100.+i, peak_pa=150.+i*20, point_displacement_m=[1., 2., 3.],
                 min_mean_ratio=.5) for i in range(3)]
    assert diagnose(rows, .05)["possible_singularity"]
    rows[-1].update(peak_pa=170., min_mean_ratio=.05, region_cells=11)
    result = diagnose(rows, .05)
    assert not result["possible_singularity"]
    # The first step still exceeds the stress limit, even though the last peak is stable.
    assert result["warnings"] == [
        "Review regional peak stress.",
        "Local resolution did not increase. Check sizing fields and surface curvature.",
        "Inspect poorly shaped cells using Mesh mean ratio.",
    ]


def boxes(kit):
    """Produce two small real STEPs in the manufactured installation fixture."""
    gmsh = pytest.importorskip("gmsh")
    pytest.importorskip("OCP")
    fixture(kit)
    record = json.loads((kit/"load-path.json").read_bytes())
    manifest = json.loads((kit/"structure.json").read_bytes())
    gmsh.initialize([], readConfigFiles=False, interruptible=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        for i, part in enumerate(record["parts"]):
            gmsh.clear()
            gmsh.model.add("block")
            gmsh.model.occ.addBox(0., 0., -5.*i, 10., 10., 5.)
            gmsh.model.occ.synchronize()
            step = kit/("part-"+part["name"]+".step")
            gmsh.write(str(step))
            part.update(volume_mm3=500., centroid_mm=[5., 5., 2.5-5.*i], sha256=sha256(step.read_bytes()).hexdigest())
    finally:
        gmsh.finalize()
    record["patches"]["A|B"] = [[x, y, 0., .0001/4] for x in (.002, .008) for y in (.002, .008)]
    table = kit/"connections.csv"
    table.write_bytes(table.read_bytes().replace(b",0,0,50", b",0,0,100"))
    record["schedules"][table.name] = sha256(table.read_bytes()).hexdigest()
    raw = json.dumps(record).encode()
    (kit/"load-path.json").write_bytes(raw)
    packet = dict(version=1, bodies=["A", "B"], channels=[], studies=[],
                  installation_sha256=sha256(raw).hexdigest(), design_sha256=record["design_sha256"],
                  plan_sha256=record["plan_sha256"])
    head, body = b"ISO-10303-21;\n", json.dumps(packet).encode()
    assembly = head+b"/*HELIX-CONNECTIONS-1 "+sha256(head+body).hexdigest().encode()+b" "+b64encode(body)+b"*/\n"
    (kit/"structure.step").write_bytes(assembly)
    pin = manifest["assembly"]["sha256"] = sha256(assembly).hexdigest()
    (kit/"structure.json").write_text(json.dumps(manifest))
    return pin


@pytest.mark.skipif(os.getenv("ANVIL_GMSH_TEST") != "1", reason="requires Gmsh and OCC")
def test_verified_automatic_series(tmp_path):
    from anvil.fitted_worker import isolated
    from anvil.fitted_study import prepare, study
    from anvil.fitted_strength import assess, replay_three
    root = tmp_path/"kit"
    pin = boxes(root)
    cfg = dict(supports=[dict(part="B")], reviewed_step_sha256=pin, size_mm=3.,
               forces_n={"A": [1., 0., 0.]})
    path, preview = prepare(root, cfg, tmp_path/"baseline")
    study(path, solve_pin=preview)
    source = (path/"solution/report.json").read_bytes()
    request = dict(mode="refine_peak", directory=str(path), pin=preview,
                   report=digest(json.loads(source)), output=str(tmp_path/"out"),
                   radius_mm=3., first_mm=1., second_mm=.6, tolerance_percent=5., part="A")
    receipt = isolated(request, Event())
    assert receipt["baseline_report"] == request["report"]
    assert "Local refinement of A" in describe(receipt["local"])
    levels = receipt["member_trends"]
    assert len(levels) == 3 and levels[1]["focus"]["centre_mm"] == levels[2]["focus"]["centre_mm"]
    fine = study(receipt["directory"])
    assert fine["preview"]["sha256"] == receipt["pin"]
    assert assess(fine["report"]["parts"], {}, levels)["A"]["mesh"]
    folder = Path(receipt["directory"])
    middle = next(p for p in folder.parent.glob("installed-*") if p != folder)
    saved = json.loads((folder.parent/"comparison.json").read_bytes())
    repeat = dict(directory=str(folder), coarse=str(path), middle=str(middle),
                  pin=receipt["pin"], report=receipt["report"])
    assert replay_three(repeat, print) == saved["member_trends"] == levels
    continue_job = dict(request, directory=str(middle), pin=levels[1]["preview_sha256"],
                        report=digest(json.loads((middle/"solution/report.json").read_bytes())),
                        first_mm=.8, second_mm=.6)
    with pytest.raises(ValueError, match="captured member"):
        isolated(dict(continue_job, part="B"), Event())
    continued = isolated(continue_job, Event())
    assert continued["local"]["centre_mm"] == receipt["local"]["centre_mm"]
    assert continued["local"]["samples"][-1] == receipt["local"]["samples"][-1]
    assert receipt["local"]["samples"][2]["region_cells"] > receipt["local"]["samples"][0]["region_cells"]
    assert (path/"solution/report.json").read_bytes() == source
    from anvil.fitted_adaptive import run
    with pytest.raises(ValueError, match="outside"):
        run(dict(request, output=str(path)), print)
    with pytest.raises(ValueError, match="change limit"):
        run(dict(request, tolerance_percent=0), print)
    with pytest.raises(ValueError, match="changed"):
        run(dict(request, report="0"*64), print)


@pytest.mark.skipif(os.getenv("ANVIL_GMSH_TEST") != "1", reason="requires Gmsh and OCC")
def test_peak_refinement_recaptures_reviewed_pressure(tmp_path, monkeypatch):
    pytest.importorskip("whisper.pressure_exchange")
    import test_pressure_exchange as producer
    from anvil.fitted_adaptive import run
    from anvil.fitted_study import prepare, study
    wall = producer.MESH.replace(b"1 0 0 1\n", b"0.01 0 0 1\n").replace(b"0 1 0 2\n", b"0 0.01 0 2\n")
    monkeypatch.setattr(producer, "MESH", wall)
    flow = producer.source(tmp_path, surface_csv=(
        "Global_Index,x,y,z,Pressure\n0,0,0,0,101325\n1,.01,0,0,101325\n2,0,.01,0,101325\n"))
    kit = tmp_path/"kit"
    cfg = dict(supports=[dict(part="A")], reviewed_step_sha256=boxes(kit), size_mm=3.,
               flight=dict(markers=["interface"], reference_pa=100325., targets=["B"]))
    path, pin = prepare(kit, cfg, tmp_path/"baseline", pressure_source=flow)
    base = study(path, solve_pin=pin)
    request = dict(directory=str(path), pin=pin, report=digest(json.loads((path/"solution/report.json").read_bytes())),
                   part="B", output=str(tmp_path/"out"), radius_mm=3., first_mm=1., second_mm=.6, tolerance_percent=5.)
    result = run(request, print)
    fine = study(result["directory"])
    for view in (base, fine):
        source = view["preview"]["data"]["audit"]["sources"]["whisper"][0]
        assert source["source"]["force_n"] == pytest.approx([0., 0., -.05])
    assert len({level["case_sha256"] for level in result["member_trends"]}) == 1
