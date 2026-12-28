"""Independent expansion, restraint, mixed-load and compatible-gradient oracles."""

from pathlib import Path
from copy import deepcopy
from types import SimpleNamespace
import os
import numpy as np
import pytest
from pydantic import ValidationError
from anvil.thermal_solids import SolidThermalCase
from anvil.thermal_solid_archives import read_thermal_solid_run
from anvil.thermoelastic_solids import ThermoelasticCase, ThermoelasticBody, prepare_thermoelastic_case, render_thermoelastic_deck
from anvil.thermoelastic_results import thermoelastic_result
from anvil.thermoelastic_acceptance import benchmark_setup
from anvil.solids import GAUSS, SolidSupport, SolidSurfaceLoad, applied_forces

THERMAL = Path(__file__).parent/"fixtures/thermal_solid_native/composite"


def analytical_case(name):
    """Synthetic unit-test state, not a claimed native archive."""
    source = read_thermal_solid_run(THERMAL)
    thermal = source["case"]
    data = thermal.model_dump()
    gradient = name.startswith("gradient_composite")
    if not gradient and name != "composite_axial_fixed":
        data["bodies"] = [dict(name="solid", conductivity_w_mk=20, elements=list(range(len(thermal.mesh.tetrahedra))))]
        data["interfaces"] = []
    if not gradient:
        for bc in data["boundaries"]:
            bc["temperature_k"] = 350
    thermal = SolidThermalCase.model_validate(data)
    settings, u, stress, _ = benchmark_setup(thermal, name)
    x, tet = np.array(thermal.mesh.nodes), np.array(thermal.mesh.tetrahedra)
    fixed = {(s.node, d) for s in settings.supports for d in s.dofs}
    for r in settings.support_regions:
        fixed.update((n, d) for n in thermal.mesh.region_nodes(r.region) for d in r.dofs)
    materials = {m.name: m for m in settings.materials}
    temperature = (400-(100/(.04/10+.06/40))*(np.minimum(x[:, 0], .04)/10+np.maximum(x[:, 0]-.04, 0)/40)
                   if gradient else np.full(len(x), 350.))
    c = ThermoelasticCase(name=name, mesh=thermal.mesh, bonds=thermal.interfaces,
        bodies=[ThermoelasticBody(name=b.name, elements=b.elements, material=materials[b.name].material,
            expansion_per_k=materials[b.name].expansion_per_k) for b in thermal.bodies],
        reference_temperature_k=settings.reference_temperature_k, temperature_k=temperature.tolist(),
        supports=[SolidSupport(node=n, dofs=[d]) for n, d in sorted(fixed)], surface_loads=settings.surface_loads,
        thermal_request_sha256="0"*64, thermal_report_sha256="0"*64)
    total, energy = np.zeros_like(stress), np.zeros(stress.shape[:2])
    for body in c.bodies:
        ids = body.elements
        if gradient:
            ipx = np.einsum('qn,en->eq', GAUSS, x[tet[ids, :4], 0])
            total[ids, :, :3] = (-1e-5*(100/(.04/10+.06/40))/10*(ipx-.04))[:, :, None]
        else:
            elastic = stress[ids, :, :3]/body.material.young_modulus_pa
            elastic = (1+body.material.poisson_ratio)*elastic - body.material.poisson_ratio*np.sum(elastic, axis=2)[:, :, None]
            total[ids, :, :3] = elastic+body.expansion_per_k*(350-c.reference_temperature_k)
            energy[ids] = .5*np.sum(elastic*stress[ids, :, :3], axis=2)
    native = np.zeros_like(x)
    if np.any(stress):
        if name == "fully_constrained":
            loads = [SolidSurfaceLoad(region=r, pressure_pa=-stress[0, 0, 0]) for r in ("xmin", "xmax", "ymin", "ymax", "zmin", "zmax")]
        else:
            force = stress[0, 0, 0]*.02**2
            loads = [SolidSurfaceLoad(region="xmin", total_force_n=[-force, 0, 0]),
                     SolidSurfaceLoad(region="xmax", total_force_n=[force, 0, 0])]
        native = applied_forces(SimpleNamespace(mesh=c.mesh, forces=[], surface_loads=loads))
    return c, dict(displacement_m=u.tolist(), native_force_n=native.tolist(),
        nodal_stress_pa=np.zeros((len(x), 6)).tolist(), ip_stress_pa=stress.tolist(),
        ip_strain_tensor=total.tolist(), ip_energy_density_j_m3=energy.tolist())


@pytest.mark.parametrize("name", ["uniform_free", "contraction", "fully_constrained", "axial_loaded", "no_expansion",
                                 "isothermal", "composite_axial_fixed", "gradient_composite_coarse"])
def test_independent_analytical_limits(name):
    c, raw = analytical_case(name)
    result = thermoelastic_result(c, raw)
    assert result["passed"], {k: v for k, v in result["checks"].items() if v > 1}
    assert abs(2*result["strain_energy_j"]+result["thermal_strain_work_j"]-result["external_work_j"]) < 1e-8
    if name == "fully_constrained":
        assert result["strain_energy_j"] > 0 and result["external_work_j"] == 0
        assert result["thermal_strain_work_j"] < 0
    if name == "composite_axial_fixed":
        np.testing.assert_allclose(result["bonds"][0]["force_on_a_n"], -np.array(result["bonds"][0]["force_on_b_n"]), atol=1e-7)
        assert result["bonds"][0]["force_on_a_n"][0] < 0
    assert "nodal_stress_pa" not in result


@pytest.mark.parametrize("change", ["temperature", "alpha", "reference", "modulus", "displacement", "strain", "stress", "reaction", "energy"])
def test_wrong_physics_is_rejected(change):
    c, raw = analytical_case("fully_constrained" if change in {"temperature", "alpha", "reference", "modulus", "energy"} else "axial_loaded")
    if change == "temperature": c.temperature_k = [v+10 for v in c.temperature_k]
    elif change == "alpha": c.bodies[0].expansion_per_k *= 1.1
    elif change == "reference": c.reference_temperature_k += 10
    elif change == "modulus": c.bodies[0].material.young_modulus_pa *= 1.1
    elif change == "displacement": raw["displacement_m"][-1][0] += 1e-3
    elif change == "strain": raw["ip_strain_tensor"][0][0][0] += .001
    elif change == "stress": raw["ip_stress_pa"][0][0][0] += 1e7
    elif change == "reaction": raw["native_force_n"][c.supports[0].node][0] += 1000
    else: raw["ip_energy_density_j_m3"][0][0] += 1e6
    assert not thermoelastic_result(c, raw)["passed"]


def test_prepare_and_deck_use_checked_native_temperature_and_explicit_initial_state():
    thermal = read_thermal_solid_run(THERMAL)
    settings, _, _, _ = benchmark_setup(thermal["case"], "gradient_composite_coarse")
    c = prepare_thermoelastic_case(THERMAL, settings)
    assert c.temperature_k == thermal["result"]["temperature_k"]
    assert c.mesh == thermal["case"].mesh and c.bonds == thermal["case"].interfaces
    deck = render_thermoelastic_deck(c)
    assert deck.count("*EXPANSION") == 2 and deck.count("*INITIAL CONDITIONS, TYPE=TEMPERATURE") == 1
    assert f"ALLN, {c.reference_temperature_k:.12e}" in deck
    assert "1.000000000000e-05" in deck and "4.000000000000e-05" in deck
    assert "*TEMPERATURE\n" in deck and "*INITIAL CONDITIONS" in deck[:deck.index("*STEP")]
    assert "NLGEOM" not in deck and "E, ENER" in deck


@pytest.mark.parametrize("change", ["missing_T", "nan_T", "negative_T", "huge_T", "large_strain", "missing_material", "per_body_reference", "duplicate_material"])
def test_invalid_request_refused(change):
    c, _ = analytical_case("uniform_free")
    d = c.model_dump()
    if change == "missing_T": d["temperature_k"].pop()
    elif change == "nan_T": d["temperature_k"][0] = float("nan")
    elif change == "negative_T": d["temperature_k"][0] = -1
    elif change == "huge_T": d["temperature_k"][0] = 10001
    elif change == "large_strain": d["bodies"][0]["expansion_per_k"] = .001
    elif change == "missing_material": d["bodies"][0].pop("material")
    elif change == "per_body_reference": d["bodies"][0]["reference_temperature_k"] = 300
    else: d["bodies"] *= 2
    with pytest.raises(ValidationError): ThermoelasticCase.model_validate(d)


def test_fresh_native_pipeline(tmp_path):
    if not (os.environ.get("ANVIL_CALCULIX_EXECUTABLE") and os.environ.get("ANVIL_ELMER_EXECUTABLE") and os.environ.get("ANVIL_GMSH_TEST") == "1"):
        pytest.skip("Set both native executables and ANVIL_GMSH_TEST=1 for fresh Elmer → CalculiX acceptance")
    from anvil.thermoelastic_acceptance import thermoelastic_acceptance
    _, report = thermoelastic_acceptance(tmp_path)
    assert report["passed"], report
    assert len(report["benchmarks"]) == 9 and report["refinement_passed"]


def test_written_loads_are_stable_under_quadrature_roundoff(monkeypatch):
    import anvil.solids as solids

    c, _ = analytical_case("axial_loaded")
    reference = render_thermoelastic_deck(c)
    original = solids.applied_forces
    def perturbed(case, **options):
        loads = original(case, **options)
        # Preserve actual zero DOFs, perturb active surface weights including
        # mathematically zero corner terms by ordinary library-level roundoff.
        nodes = case.mesh.region_nodes("xmax")
        loads[nodes, 0] += np.linspace(-1e-12, 1e-12, len(nodes))
        return loads
    monkeypatch.setattr(solids, "applied_forces", perturbed)
    assert render_thermoelastic_deck(c) == reference


def test_native_short_workspace_and_precancellation(tmp_path, monkeypatch):
    if not os.environ.get("ANVIL_CALCULIX_EXECUTABLE"):
        pytest.skip("Set ANVIL_CALCULIX_EXECUTABLE for coupled short-workspace/cancellation regression")
    import threading
    from anvil import calculix
    from anvil.native_workspace import native_workspace
    from anvil.thermoelastic_solids import solve_thermoelastic
    from anvil.thermoelastic_archives import read_thermoelastic_run
    from anvil.mystran_native import NativeCheckError
    from anvil.thermoelastic_acceptance import benchmark_setup
    import json

    setup, *_ = benchmark_setup(read_thermal_solid_run(THERMAL)["case"], "gradient_composite_coarse")
    c = prepare_thermoelastic_case(THERMAL, setup)
    monkeypatch.setenv("ANVIL_CALCULIX_WORK_ROOT", str(tmp_path/"short"))
    monkeypatch.setattr(calculix, "_native_workspace", lambda work, report: native_workspace(work, report, short_path=True))
    path = solve_thermoelastic(c, THERMAL, tmp_path/"long archive path")
    assert read_thermoelastic_run(path)["result"]["passed"]
    cancel = threading.Event();cancel.set()
    with pytest.raises(NativeCheckError) as caught:
        solve_thermoelastic(c, THERMAL, tmp_path/"cancelled", cancel_event=cancel)
    failed = caught.value.directory
    report = json.loads((failed/"run.json").read_text())
    assert not report["passed"] and not report["native_solver_executed"]
    assert (failed/"thermal-source.zip").is_file()
    with pytest.raises(ValueError): read_thermoelastic_run(failed)
