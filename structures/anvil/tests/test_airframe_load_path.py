"""Load ownership, actual conforming faces and native end-to-end checks."""
import json
import os
from threading import Event

import numpy as np
import pytest

from anvil.airframe_load_path import PathLoads, prepare_path, read_path, run_path
from anvil.airframe_path_mesh import panel_assembly
from anvil.assemblies import BodyAcceleration, BondedAssemblyCase, assembly_topology
from anvil.curved_transfer import structural_surface
from anvil.io import case_digest
from anvil.solids import SolidSupport, applied_forces


@pytest.fixture(scope="module")
def base():
    return panel_assembly(dict(spans=3, half_chord_cells=1))


def acceleration(base):
    return BodyAcceleration(density_kg_m3={b.name: 2000.+i*100 for i,b in enumerate(base.bodies)},
                            gravity_m_s2=[0,0,-9.81], frame_m_s2=[.3,0,.5])


def wall_packet(base, region, value):
    wall = structural_surface(base.mesh, region)
    return dict(format="whisper-pressure-surface", schema_version=1, units="SI",
                normal_convention="solid_outward", points_m=wall["x"].tolist(),
                triangles=wall["t"].tolist(), absolute_pressure_pa=[101325+value]*len(wall["x"]),
                reference_pressure_pa=101325., source_run_id="fixture", source_execution_sha256="a"*64,
                marker=region)


def test_airframe_panel_geometry_and_signs(base):
    initial = case_digest(base)
    case, audit = prepare_path(base, PathLoads(pressure_pa=500))
    assert initial == case_digest(base) and "body_acceleration" not in base.model_dump()
    assert len(assembly_topology(case)["bonds"]) == 3
    np.testing.assert_allclose(audit["wall_force_n"], [0,0,-28], atol=1e-10)
    assert {s.node for s in case.supports} == set(case.mesh.region_nodes("fitting_mount"))
    # Independent integral of the root moment for a linearly tapered chord.
    xyz = np.asarray(case.mesh.nodes)
    total = np.cross(xyz, applied_forces(case)).sum(axis=0)
    np.testing.assert_allclose(total, [-500*.4**2*(.16+2*.12)/6,0,0], atol=1e-10)
    _, reverse = prepare_path(base, PathLoads(region="lower_wall", pressure_pa=500))
    np.testing.assert_allclose(reverse["wall_force_n"], [0,0,28], atol=1e-10)


def test_two_separate_matching_pressure_markers(base):
    upper = wall_packet(base, "upper_wall", 500.)
    lower = wall_packet(base, "lower_wall", 250.)
    loads = PathLoads(second_region="lower_wall")
    case, audit = prepare_path(base, loads, upper, second_packet=lower)
    assert not case.surface_loads
    assert set(audit["transfer"]) == {"upper_wall","lower_wall"}
    np.testing.assert_allclose(audit["wall_force_n"], [0,0,-14], atol=1e-9)
    with pytest.raises(ValueError, match="same verified"):
        prepare_path(base, loads, upper, second_packet=dict(lower, source_run_id="earlier"))
    with pytest.raises(ValueError):
        prepare_path(base, loads, lower, second_packet=upper)
    with pytest.raises(ValueError):
        prepare_path(base, PathLoads(pressure_pa=4), upper)


def test_consistent_inertia_respects_material_ownership(base):
    acc = acceleration(base)
    point = base.mesh.region_nodes("lower_wall")[-1]
    loads = PathLoads(pressure_pa=500., acceleration=acc, point_node=point, point_n=[1,2,3])
    case, audit = prepare_path(base, loads)
    masses = np.array([.14*.4*.003, .14*.4*.003, .008*.4*.04, .16*.025*.02])*np.arange(2000,2400,100)
    expected = masses[:,None]*[-.3,0,-10.31]
    np.testing.assert_allclose(acc.contributions(case).sum(axis=1), expected, atol=1e-10)
    np.testing.assert_allclose(audit["applied_force_n"], expected.sum(axis=0)+[1,2,-25], atol=1e-9)
    assert BondedAssemblyCase.model_validate_json(case.model_dump_json()) == case
    joint = assembly_topology(case)["bonds"][0]["nodes"][0]
    data = case.model_dump(mode="json")
    data["forces"].append(dict(node=joint, force_n=[1.,0.,0.]))
    with pytest.raises(ValueError, match="mass contributions"):
        BondedAssemblyCase.model_validate(data)
    with pytest.raises(ValueError):
        prepare_path(base, PathLoads(pressure_pa=5, point_node=joint, point_n=[1,0,0]))


def test_reject_direct_restraint_and_bypass(base):
    supported = base.model_copy(deep=True)
    supported.supports.append(SolidSupport(node=base.mesh.region_nodes("upper_wall")[0]))
    with pytest.raises(ValueError, match="Restrain only"):
        prepare_path(supported, PathLoads(pressure_pa=1))
    with pytest.raises(ValueError, match="bypasses"):
        prepare_path(base, PathLoads(pressure_pa=500, spars=["lower_skin"]))
    with pytest.raises(ValueError, match="non-overlapping"):
        prepare_path(base, PathLoads(pressure_pa=500, second_region="upper_wall", second_pressure_pa=1))
    with pytest.raises(ValueError):
        panel_assembly(dict(tip_m=(0,0,.4)))
    with pytest.raises(ValueError):
        prepare_path(base, PathLoads(pressure_pa=500, acceleration=BodyAcceleration(density_kg_m3={})))


def test_review_must_match_before_native_start(base, tmp_path):
    settings = PathLoads(pressure_pa=500)
    pre = run_path(base, settings, tmp_path)
    with pytest.raises(ValueError, match="Inputs changed"):
        run_path(base, PathLoads(pressure_pa=499), tmp_path, preview_sha256=pre["audit"]["case_sha256"])
    canceled = Event()
    canceled.set()
    with pytest.raises(InterruptedError):
        run_path(base, settings, tmp_path, cancel_event=canceled)
    assert not list(tmp_path.iterdir())


@pytest.mark.skipif(not os.environ.get("ANVIL_CALCULIX_EXECUTABLE"), reason="Native CalculiX required")
@pytest.mark.parametrize("combined", [False, True])
def test_replayed_internal_path_and_reactions(tmp_path, combined):
    assembly = panel_assembly({})
    settings = PathLoads(pressure_pa=500., acceleration=acceleration(assembly) if combined else None)
    preview = run_path(assembly, settings, tmp_path)
    solved = run_path(assembly, settings, tmp_path, preview_sha256=preview["audit"]["case_sha256"],
                      executable=os.environ["ANVIL_CALCULIX_EXECUTABLE"])
    replay = read_path(solved["directory"])
    assert replay["case"] == preview["case"]
    result = replay["native"]["result"]
    assert result["passed"] and max(result["checks"].values()) <= 2e-4
    np.testing.assert_allclose(result["bodies"][-1]["support_reaction_n"],
                               -np.asarray(preview["audit"]["applied_force_n"]), atol=.002)
    if not combined:
        for index in (0, 2):
            np.testing.assert_allclose(result["bonds"][index]["force_on_b_n"], [0,0,-28], atol=.002)
    else:
        for body in result["bodies"]:
            np.testing.assert_allclose(np.add(body["applied_force_n"],body["interface_force_n"]),
                                       -np.asarray(body["support_reaction_n"]), atol=.002)
    audit = solved["directory"]/"transfer.json"
    data = json.loads(audit.read_text())
    data["wall_force_n"][2] += 1
    audit.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="audit changed"):
        read_path(solved["directory"])


def test_whisper_capture_to_explicit_prepared_skin_face(tmp_path):
    from test_pressure_exchange import source
    from anvil.solids import FACES
    # The producer fixture contains a single +Z triangle. Name just that
    # face in a larger structure and reject mapping it onto the whole panel.
    base = panel_assembly(dict(root_m=(0, -.5, -.18), tip_m=(2, -.5, -.18),
        chord_m=3, tip_chord_m=3, clear_height_m=.3, skin_m=.03, web_m=1,
        fitting_length_m=.2, spans=2, half_chord_cells=1))
    x = np.array(base.mesh.nodes)
    match = {(0.,0.,0.), (1.,0.,0.), (0.,1.,0.)}
    selected = [(e,f) for e,f in base.mesh.face_regions["upper_wall"] if
                {tuple(x[base.mesh.tetrahedra[e][i]]) for i in FACES[f-1][:3]} == match]
    assert len(selected) == 1
    base.mesh.face_regions["patch"] = selected
    run = source(tmp_path)
    kwargs = dict(output=tmp_path/"studies", source=run, marker="interface", reference=100325.)
    result = run_path(base, PathLoads(region="patch"), **kwargs)
    np.testing.assert_allclose(result["audit"]["wall_force_n"], [0,0,-500], atol=1e-8)
    assert result["case"].mesh.provenance["airframe_path"]["pressure_sha256"]
    with pytest.raises(ValueError):
        run_path(base, PathLoads(), **kwargs)
    (run/"native_case/surface_flow.csv").write_text("changed")
    with pytest.raises(ValueError):
        run_path(base, PathLoads(region="patch"), **kwargs, preview_sha256=result["audit"]["case_sha256"])
    assert not list((tmp_path/"studies").iterdir())


def test_prepared_assembly_uses_exact_card_revisions(base, tmp_path):
    from anvil.airframe_path_setup import build_inputs
    path = tmp_path/"bare.json"
    path.write_text(base.model_dump_json(), encoding="utf-8")
    fields = dict(assembly=str(path), spars="main_spar", mounts="root_fitting",
        region="upper_wall", gravity="0,0,-9.81", frame="0,0,0", foundry=True,
        whisper=False, pressure="500", node="", point="0,0,0", dual=False)
    cards = {b.name: dict(name=b.name+" card r1", E=60e9+i*1e9, nu=.28, density=1900+i*200)
             for i,b in enumerate(base.bodies)}
    assembly, loads = build_inputs(fields, cards)
    assert assembly.bodies[2].material.young_modulus_pa == 62e9
    assert loads.acceleration.density_kg_m3["main_spar"] == 2300
    assert base.bodies[2].material != assembly.bodies[2].material
    del cards["lower_skin"]
    with pytest.raises(ValueError, match="density"):
        build_inputs(fields, cards)
