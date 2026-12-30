"""Analytic element checks plus solution-bound studies on a HELIX kit."""
from hashlib import sha256
import json

import numpy as np
import pytest
pytest.importorskip("scipy")
from scipy import sparse

from anvil.fitted_modes import mass_kernel, initial_stress, spectrum
from anvil.fitted_sections import fraction, material_record
from anvil.fitted_case import digest
from anvil.composite_laminates import canonical, ZoneSection
from anvil.helix_connections import Card
from anvil.fitted_study import study, prepare
from test_fitted_assembly import mesh, fixture, CARD, TET
from test_fitted_program import solved, run


def zone():
    material = dict(name="test-ply", source="manufactured", revision="1", e1_pa=1.e9,
                    e2_pa=1.e9, nu12=0., g12_pa=.5e9, density_kg_m3=1200.)
    raw = dict(version="coreweave-zone-section-v1", project_sha256="c"*64, source_sha256="a"*64,
               geometry_revision="d"*64, schedule_revision="e"*64, provenance=None, zone_id="f"*32,
               label="A", faces=[1], area_m2=1.e-4/6, x=[1., 0., 0.], y=[0., 1., 0.], z=[0., 0., 1.],
               materials={"a": material}, plies=[dict(ply_id=str(i)*32, material="a",
                angle_deg=90.*i, thickness_m=.005) for i in range(2)])
    section = ZoneSection.model_validate(raw).model_dump(mode="json")
    return dict(origin=dict(kind="coreweave-zone", section=section,
                            section_sha256=sha256(canonical(section)).hexdigest()),
                e3_pa=1.e9, g13_pa=.5e9, g23_pa=.5e9, source="synthetic")


def test_cuts_and_affine_mass_moments():
    z = np.array([[0., 0., 0., 1.], [0., 0., 1., 1.], [0., 1., 1., 1.]])
    assert fraction(z, .5) == pytest.approx([.875, .5, .125])
    for level in np.arange(.1, 1., .1):
        values = [fraction(np.column_stack((z, col)), level) for col in z.T]
        assert np.mean(values, axis=0) == pytest.approx(fraction(z, level))


def test_section_reproduces_matching_isotropic_limit(solved):
    stack = zone()
    r = run(solved, "materials", sections={"A": stack})
    v = study(solved["directory"])
    assert r["bindings"]["A"]["mass_kg"] == pytest.approx(.0002)
    assert r["motion_mm"]["A"] == pytest.approx(np.linalg.norm(v["u"], axis=1).max()*1000, rel=2.e-8)
    stack["origin"]["section"]["plies"][0]["angle_deg"] = 12.
    with pytest.raises(ValueError, match="identity"):
        run(solved, "materials", sections={"A": stack})


def test_foundry_substitution(solved):
    f = pytest.importorskip("skyfall.foundry")
    doc = dict(id="synthetic-test", revision=2, family="alloy", label="Unit fixture", grade="Demo only",
               form="Sheet", condition="Test", properties={key: dict(value=v, unit=f.PROPERTIES[key][1],
                   basis="synthetic_demo", conditions="Test only", source=dict(reference="software",
                    revision="2", locator="test")) for key, v in dict(density=2400., young_modulus=2.e9,
                    poisson_ratio=.2).items()})
    r = run(solved, "materials", foundry={"A": doc})
    assert r["bindings"]["A"]["mass_kg"] == pytest.approx(.0004)
    ref = r["bindings"]["A"]["foundry"]
    assert ref["revision"] == 2
    with pytest.raises(ValueError, match="pin"):
        material_record(dict(doc, revision=3), dict(foundry=dict(ref=ref)))


def test_linear_combinations_and_envelopes(solved):
    cases = [dict(name="One"), dict(name="Reverse", acceleration=-2., member_forces=-2.)]
    r = run(solved, "campaign", cases=cases)
    a, b = r["cases"]
    assert r["envelope"]["A"]["stress_mpa_case"] == "Reverse"
    for key in ("motion_mm", "stress_mpa"):
        assert b["members"]["A"][key] == pytest.approx(2*a["members"]["A"][key])
    assert b["reaction"]["force_n"] == pytest.approx(-2*np.array(a["reaction"]["force_n"]))
    for bad in ([cases[0]]*2, [dict(name="Bad", individual_events={3: 2.})],
                [dict(name="Bad", pressure=3.)]):
        with pytest.raises(ValueError):
            run(solved, "campaign", cases=bad)


@pytest.mark.parametrize("width", [4, 10])
def test_mass_and_initial_stress(width):
    from anvil.solids import EDGES
    nodes = TET/.01
    if width == 10:
        nodes = np.vstack((nodes, nodes[np.array(EDGES)].mean(axis=1)))
    M = mass_kernel(width)
    assert np.linalg.eigvalsh(M).min() > 0.
    assert M.sum() == pytest.approx(1.)
    x = nodes[:, 0]
    assert x@M@x == pytest.approx(.1)
    kg, = initial_stress(nodes[None], nodes[None]*[-.001, 0., 0.], Card(**CARD))
    assert x@kg@x == pytest.approx(-1.e6/6)
    assert abs(kg.sum()) < 1.e-8


@pytest.mark.parametrize("n", [6, 135])
def test_reciprocal_eigenpairs(n):
    k = sparse.diags(np.arange(1., n+1))
    r = list(spectrum(k, lambda v: 2*v, 3))
    assert [v for v, _, _ in r] == pytest.approx([.5, 1., 1.5])
    assert max(error for _, _, error in r) < 1.e-6


def test_modes_and_buckling(solved):
    rows = run(solved, "modes", count=3)["modes"]
    assert len(rows) == 3 and rows[0]["frequency_hz"] > 0.
    r = run(solved, "buckling", count=1)
    assert r["modes"][0]["critical_load_multiplier"] > 0.


@pytest.mark.parametrize("moving", [True, False])
def test_equipment_mass_and_modal_response(tmp_path, monkeypatch, moving):
    from test_fitted_conditions import LAYOUT, ITEM, group, settings
    kit = tmp_path/"kit"
    cfg = settings(fixture(kit, installation=LAYOUT), supports=[dict(part="B")],
                   interfaces=dict(flexible_mounts=moving), equipment=dict(mounts={ITEM: group()}))
    monkeypatch.setattr("anvil.fitted_study.generate", mesh)
    path, pin = prepare(kit, cfg, tmp_path/"out")
    value = study(path, solve_pin=pin)
    req = dict(mode="program", directory=str(path), pin=pin,
               report=digest(json.loads((path/"solution"/"report.json").read_bytes())))
    result = run(req, "modes", count=2)
    assert result["mounted_mass_kg"] == pytest.approx(value["preview"]["data"]["audit"]["sources"]["equipment"]["mass_kg"])
    assert min(m["frequency_hz"] for m in result["modes"]) > 0.


@pytest.mark.parametrize("order", ["C3D4", "C3D10"])
def test_free_combination_on_surface_load(tmp_path, monkeypatch, order):
    from test_fitted_conditions import load, settings
    kit = tmp_path/"kit"
    cfg = settings(fixture(kit), free_flight=True, supports=[], element_type=order,
                   events=[load("Launch")])
    monkeypatch.setattr("anvil.fitted_study.generate", mesh)
    path, pin = prepare(kit, cfg, tmp_path/"out")
    study(path, solve_pin=pin)
    req = dict(mode="program", directory=str(path), pin=pin,
               report=digest(json.loads((path/"solution"/"report.json").read_bytes())))
    result = run(req, "campaign", cases=[dict(name="Launch"),
                  dict(name="Scaled", individual_events={"1": 2.})])
    a, b = result["cases"]
    assert b["members"]["A"]["motion_mm"] == pytest.approx(2*a["members"]["A"]["motion_mm"])
    assert b["reaction"]["force_n"] == [0., 0., 0.]
    for row in (a, b):
        for field in ("force_n", "moment_nm"):
            assert np.add(row["external"][field], row["balancing"][field]) == pytest.approx([0.]*3, abs=1.e-9)
