"""Bonded-body contracts, independent axial patch and archived native evidence."""

import json
from pathlib import Path
from types import SimpleNamespace
import numpy as np
import pytest
from pydantic import ValidationError
from anvil.assemblies import BondedAssemblyCase, assembly_topology, render_assembly_deck, export_assembly_input
from anvil.assembly_meshing import BondedBarRequest, validate_bar_case
from anvil.assembly_results import assembly_result
from anvil.assembly_archives import read_assembly_run
from anvil.models import CaseError
from anvil.solids import SolidSurfaceLoad, applied_forces, GAUSS, gradients, strain_vector

FIXTURE = Path(__file__).parent / "fixtures/assembly_native/two_material"


@pytest.fixture
def case():
    return BondedAssemblyCase.model_validate_json((FIXTURE / "request.json").read_text())


def test_partition_and_per_body_deck(case):
    topology = assembly_topology(case)
    assert set(topology["owners"]) == {0, 1}
    assert len(topology["bonds"]) == 1
    assert set(topology["bonds"][0]["nodes"]) == topology["body_nodes"][0] & topology["body_nodes"][1]
    deck = render_assembly_deck(case)
    assert deck.count("*MATERIAL,") == deck.count("*SOLID SECTION,") == 2
    assert "ELSET=BODY_1, MATERIAL=MATERIAL_1" in deck
    assert "ELSET=BODY_2, MATERIAL=MATERIAL_2" in deck
    assert "7.000000000000e+10" in deck and "2.100000000000e+11" in deck
    assert "*TIE" not in deck and "*CONTACT" not in deck
    assert deck == (FIXTURE / "native/model.inp").read_text()


@pytest.mark.parametrize("mutation", ["missing_element", "duplicate_element", "unknown_element", "bool_element",
    "duplicate_body", "duplicate_bond", "unknown_body", "same_body", "no_bond", "unsupported_bond",
    "disconnected_body", "support_at_bond", "force_at_bond", "surface_touches_bond", "incompressible", "name_injection"])
def test_refuse_ambiguous_or_unsupported_assemblies(case, mutation):
    data = case.model_dump()
    node = assembly_topology(case)["bonds"][0]["nodes"][0]
    if mutation == "missing_element": data["bodies"][0]["elements"].pop()
    elif mutation == "duplicate_element": data["bodies"][1]["elements"].append(data["bodies"][0]["elements"][0])
    elif mutation == "unknown_element": data["bodies"][0]["elements"][0] = len(case.mesh.tetrahedra)
    elif mutation == "bool_element": data["bodies"][0]["elements"][0] = True
    elif mutation == "duplicate_body": data["bodies"][1]["name"] = data["bodies"][0]["name"]
    elif mutation == "duplicate_bond": data["bonds"] *= 2
    elif mutation == "unknown_body": data["bonds"][0]["body_b"] = "absent"
    elif mutation == "same_body": data["bonds"][0]["body_b"] = data["bonds"][0]["body_a"]
    elif mutation == "no_bond": data["bonds"] = []
    elif mutation == "unsupported_bond": data["bonds"][0]["kind"] = "contact"
    elif mutation == "disconnected_body":
        e = case.mesh.face_regions["xmin"][0][0]
        data["bodies"][0]["elements"].remove(e)
        data["bodies"][1]["elements"].append(e)
    elif mutation == "support_at_bond": data["supports"].append(dict(node=node, dofs=[1]))
    elif mutation == "force_at_bond": data["forces"].append(dict(node=node, force_n=[1, 0, 0]))
    elif mutation == "surface_touches_bond": data["surface_loads"][0]["region"] = "ymax"
    elif mutation == "incompressible": data["bodies"][1]["material"]["poisson_ratio"] = .499
    else: data["bodies"][0]["name"] = "left\n*ELASTIC"
    with pytest.raises(ValidationError):
        BondedAssemblyCase.model_validate(data)


def analytic_fields(case):
    """Piecewise affine axial solution: sigma=F/A, epsilon=sigma/E in each body.

    No stiffness solver, volume stress recovery or stored native values are used.
    End reactions use the already qualified quadratic surface-load integration.
    """
    x = np.asarray(case.mesh.nodes)
    sigma = 1000 / (.02 * .02)
    e1, e2 = [b.material.young_modulus_pa for b in case.bodies]
    u = np.zeros_like(x)
    u[:, 0] = sigma * (np.minimum(x[:, 0], .04)/e1 + np.maximum(x[:, 0]-.04, 0)/e2)
    ne, nn = len(case.mesh.tetrahedra), len(x)
    strain, stress = np.zeros((ne, 4, 6)), np.zeros((ne, 4, 6))
    energy = np.zeros((ne, 4))
    for body in case.bodies:
        strain[body.elements, :, 0] = sigma/body.material.young_modulus_pa
        stress[body.elements, :, 0] = sigma
        energy[body.elements] = sigma*sigma/(2*body.material.young_modulus_pa)
    reaction = applied_forces(SimpleNamespace(mesh=case.mesh, forces=[], surface_loads=[
        SolidSurfaceLoad(region="xmin", total_force_n=(-1000, 0, 0))]))
    return dict(displacement_m=u.tolist(), native_force_n=(applied_forces(case)+reaction).tolist(),
                ip_stress_pa=stress.tolist(), ip_strain_tensor=strain.tolist(),
                ip_energy_density_j_m3=energy.tolist(), nodal_stress_pa=np.zeros((nn, 6)).tolist())


@pytest.mark.parametrize("moduli", [(70e9, 210e9), (210e9, 70e9), (70e9, 70e9)])
def test_independent_two_material_patch(case, moduli):
    for body, modulus in zip(case.bodies, moduli):
        body.material.young_modulus_pa = modulus
    raw = analytic_fields(case)
    result = assembly_result(case, raw)
    assert result["passed"], result["checks"]
    np.testing.assert_allclose(result["bonds"][0]["force_on_a_n"], [1000, 0, 0], atol=1e-9)
    np.testing.assert_allclose(result["bonds"][0]["force_on_b_n"], [-1000, 0, 0], atol=1e-9)
    reference = 1000 / .02**2 * (.04/moduli[0] + .06/moduli[1])
    assert result["strain_energy_j"] == pytest.approx(.5*1000*reference, rel=1e-12)
    assert sum(b["strain_energy_j"] for b in result["bodies"]) == pytest.approx(result["strain_energy_j"])
    assert not any(k.startswith("nodal_") for k in result)
    # The native nodal contour is not an assembly result field or verification input.
    raw["nodal_stress_pa"] = (np.ones((len(case.mesh.nodes), 6))*1e20).tolist()
    assert assembly_result(case, raw) == result


def test_wrong_material_cannot_pass_and_rigid_motion_has_no_strain(case):
    raw = analytic_fields(case)
    case.bodies[1].material.young_modulus_pa *= .5
    result = assembly_result(case, raw)
    assert not result["passed"] and result["checks"]["constitutive_relative"] > .4
    rotation = np.array([[0, -.02, .03], [.02, 0, -.01], [-.03, .01, 0]])
    x = np.asarray(case.mesh.nodes)
    u = x @ rotation.T + [1, 2, 3]
    for body in case.bodies:
        for e in body.elements:
            row = list(case.mesh.tetrahedra[e])
            for l in GAUSS:
                _, g, _ = gradients(x[row], l)
                np.testing.assert_allclose(strain_vector(u[row], g), 0, atol=2e-11)


@pytest.mark.parametrize("field", ["displacement_m", "native_force_n", "ip_stress_pa", "ip_strain_tensor", "ip_energy_density_j_m3"])
def test_corrupt_physics_is_refused(case, field):
    raw = analytic_fields(case)
    values = np.asarray(raw[field])
    values.flat[np.argmax(abs(values))] *= 1.1
    raw[field] = values.tolist()
    assert not assembly_result(case, raw)["passed"]


@pytest.mark.parametrize("mutation", ["recipe", "hash", "version", "material", "force", "length"])
def test_recipe_binding(case, mutation):
    request = BondedBarRequest.model_validate(case.mesh.provenance["recipe"])
    assert validate_bar_case(request, case) == case
    if mutation == "recipe": case.mesh.provenance["recipe"]["width_m"] *= 2
    elif mutation == "hash": case.mesh.provenance["recipe_sha256"] = "0"*64
    elif mutation == "version": case.mesh.provenance["gmsh_version"] = "0.0"
    elif mutation == "material": case.bodies[1].material.young_modulus_pa *= 2
    elif mutation == "force": case.surface_loads[0].total_force_n = (2000, 0, 0)
    else: request.segments[0].length_m *= 2
    with pytest.raises(CaseError):
        validate_bar_case(request, case)


def test_recorded_native_and_export_only(case, tmp_path):
    pytest.importorskip("pyccx")
    loaded = read_assembly_run(FIXTURE)
    assert loaded["result"]["passed"]
    assert loaded["result"]["displacement_m"][case.mesh.region_nodes("xmax")[0]][0] == pytest.approx(2.142857142857143e-6, rel=1e-6)
    path = export_assembly_input(case, tmp_path)
    assert json.loads((path / "run.json").read_text())["native_solver_executed"] is False
    with pytest.raises(CaseError):
        read_assembly_run(path)


@pytest.mark.parametrize("failure", ["MAX_FILE_BYTES", "MAX_WORK_BYTES", "executable_changed"])
def test_static_runner_does_not_publish_unreviewable_success(case, tmp_path, monkeypatch, failure):
    import sys
    from anvil import calculix, mystran_native
    from anvil.assemblies import solve_assembly

    pytest.importorskip("pyccx")

    def execute(argv, cwd, timeout_s, label, **options):
        if options.get("on_start"):
            options["on_start"]()
        (cwd / (label + ".stdout.log")).write_text("Version 2.23\nJob finished\n", encoding="ascii")

    monkeypatch.setattr(calculix, "_execute", execute)
    def read_fields(*args):
        # Exercise the completed/derived archive limit, after native logs have
        # already passed the separate per-process output gate.
        if failure != "executable_changed":
            monkeypatch.setattr(mystran_native, failure, 1)
        return analytic_fields(case)

    monkeypatch.setattr(calculix, "read_native_solid", read_fields)
    if failure == "executable_changed":
        hashes = iter(["a"*64, "b"*64])
        monkeypatch.setattr(calculix, "_hash", lambda path: next(hashes))
    with pytest.raises(mystran_native.NativeCheckError, match="changed|budget") as error:
        solve_assembly(case, tmp_path, executable=sys.executable)
    report = json.loads((error.value.directory / "run.json").read_text())
    assert report["native_solver_executed"] and not report["passed"]
    with pytest.raises(CaseError):
        read_assembly_run(error.value.directory)
