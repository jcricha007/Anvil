"""Compatibility of the self-contained HELIX STEP study and the ANVIL load path."""
import base64
from hashlib import sha256
import json

import numpy as np
import pytest

from anvil.airframe_load_path import prepare_path
from anvil.airframe_path_mesh import WingPanel, panel_assembly
from anvil.airframe_path_setup import build_inputs
from anvil.assemblies import render_assembly_deck
from anvil.helix_connections import identify, inputs, inspect


def transfer(wing="Wing.Right"):
    card = dict(name="Example", E_GPa=60., nu=.3, density_kg_m3=1800.)
    sources = dict(upper_skin=wing+".Skin", lower_skin=wing+".Skin",
                   main_spar=wing+".Web", root_fitting="Fuselage.Skin",
                   fore_rib=wing+".Rib.02.Fore", aft_rib=wing+".Rib.02.Aft")
    case = dict(name="Pressure", wing=wing, rib=2, upper_pa=500., lower_pa=200.,
                fitting_mm=25., gravity=[0., 0., 0.], acceleration=[0., 0., 0.], rigid=False)
    panel = dict(root_m=[0., 0., 0.], tip_m=[0., .4 if wing == "Wing.Right" else -.4, 0.],
                 chord_m=.16, tip_chord_m=.12, web_m=.008, skin_m=.003, clear_height_m=.04,
                 fitting_length_m=.025, rib_fraction=.45, rib_width_m=.002)
    study = dict(case=case, panel=panel, materials={k: dict(card) for k in sources}, sources=sources)
    return dict(version=1, bodies=sorted(set(sources.values())), channels=[], studies=[study],
                design_sha256="a"*64, plan_sha256="b"*64)


def write_step(tmp_path, data):
    # A small Part 21 envelope exercises the metadata reader without Gmsh.
    path = tmp_path/"structure.step"
    head, rest = b"ISO-10303-21;\n", b"HEADER;\nENDSEC;\nEND-ISO-10303-21;\n"
    payload = json.dumps(data).encode()
    pin = sha256(head+rest+payload).hexdigest().encode()
    path.write_bytes(head+b"/*HELIX-CONNECTIONS-1 "+pin+b" "+base64.b64encode(payload)+b"*/\n"+rest)
    return path


@pytest.mark.parametrize("wing", ["Wing.Right", "Wing.Left"])
def test_panel_route_and_orientation(tmp_path, wing):
    path = write_step(tmp_path, transfer(wing))
    pin, data = inspect(path)
    fields = dict(helix_case=(path, pin, 0), assembly="", whisper=False, foundry=False)
    base, loads = build_inputs(fields, {})
    assert len(base.bodies) == 6 and len(base.bonds) == 5
    assert base.mesh.provenance["helix"]["plan_sha256"] == data.plan_sha256
    assert base.bodies[0].material.young_modulus_pa == 60e9
    for body in base.bodies[-2:]:
        ids = np.asarray(base.mesh.tetrahedra)[body.elements].ravel()
        x = np.asarray(base.mesh.nodes)[ids, 0]
        assert x.max() < 0 if body.name == "fore_rib" else x.min() > 0
    case, audit = prepare_path(base, loads)
    assert "*STATIC,SOLVER=SPOOLES" in render_assembly_deck(case)
    assert audit["applied_force_n"] == pytest.approx([0., 0., -(.16+.12)*.2*300])
    assert audit["route"]["mounts"] == ["root_fitting"]
    assert set(audit["wall_forces_n"]) == {"upper_wall", "lower_wall"}


def test_source_identity_and_material_overrides(tmp_path):
    data = transfer()
    data["studies"][0]["case"].update(upper_pa=0., gravity=[0., 0., -9.81], acceleration=[1., 0., 0.])
    path = write_step(tmp_path, data)
    pin, _ = inspect(path)
    parts = [dict(name="Assembly/"+name) for name in reversed(data["bodies"])]
    assert identify(path.read_bytes(), parts) == []
    assert parts[0]["component"] == data["bodies"][-1].replace(".", "_")
    with pytest.raises(ValueError, match="labels"):
        identify(path.read_bytes(), parts[:-1])
    with pytest.raises(ValueError, match="FOUNDRY"):
        inputs(path, pin, 0, {"Unrelated": {}})
    link = dict(name="Reviewed", E=25e9, nu=.22, density=1000.)
    fields = dict(helix_case=(path, pin, 0), assembly="", whisper=False, foundry=True)
    base, loads = build_inputs(fields, {"Wing_Right_Skin": link})
    assert loads.region == "lower_wall" and loads.second_region is None
    assert loads.acceleration.frame_m_s2 == (1., 0., 0.)
    assert loads.acceleration.density_kg_m3["upper_skin"] == 1000.
    assert loads.acceleration.density_kg_m3["main_spar"] == 1800.
    assert [b.material.name for b in base.bodies[:3]] == ["Reviewed", "Reviewed", "Example"]
    with pytest.raises(ValueError, match="single source"):
        build_inputs(dict(fields, whisper=True), {})
    with pytest.raises(ValueError, match="changed"):
        inputs(path, pin, -1)
    data["studies"][0]["case"]["name"] = "Revised"
    write_step(tmp_path, data)
    with pytest.raises(ValueError, match="changed"):
        inputs(path, pin, 0)
    path.write_bytes(path.read_bytes()+b" ")
    with pytest.raises(ValueError, match="changed"):
        inspect(path)


def test_bad_mapping_rib_and_missing_study(tmp_path):
    data = transfer()
    data["studies"][0]["sources"]["fore_rib"] = "Wing.Left.Skin"
    with pytest.raises(ValueError, match="six panel"):
        inspect(write_step(tmp_path, data))
    data["studies"] = []
    with pytest.raises(ValueError, match="wing case"):
        inspect(write_step(tmp_path, data))
    with pytest.raises(ValueError, match="between"):
        panel_assembly(WingPanel(), rib=dict(fraction=.01, width_m=.1))
