"""Bounded source transfer, native replay, tamper refusal and immutable exports."""

from pathlib import Path
from copy import deepcopy
import io
import json
import shutil
import stat
import zipfile
import numpy as np
import pytest
from anvil.models import CaseError, SolveError
from anvil.engineering_runs import seal_run
from anvil.thermoelastic_solids import ThermoelasticCase, validate_thermal_transfer, prepare_thermoelastic_case
from anvil.thermoelastic_archives import read_thermoelastic_run, read_thermal_source, thermal_source_bytes
from anvil.thermoelastic_review import ThermoelasticReview
from anvil.thermal_solid_archives import read_thermal_solid_run
from anvil.thermoelastic_acceptance import benchmark_setup

FIXTURE = Path(__file__).parent/"fixtures/thermoelastic_native/composite"
THERMAL = Path(__file__).parent/"fixtures/thermal_solid_native/composite"


def test_portable_replay_exports_and_snapshot(tmp_path):
    folder = tmp_path/"portable"
    shutil.copytree(FIXTURE, folder)
    review = ThermoelasticReview(folder)
    assert len(review.bodies) == 2 and len(review.bonds) == 1
    assert review.reference_temperature_k == 300
    assert review.bodies[0]["maximum_temperature_k"] == pytest.approx(350, abs=1e-6)
    assert review.bonds[0]["force_on_a_n"][0] == pytest.approx(-70000/3, rel=1e-6)
    body = review.bodies
    body[0]["material"]["young_modulus_pa"] = -1
    assert review.bodies[0]["material"]["young_modulus_pa"] > 0
    one, scaled = review.spatial_data(), review.spatial_data(100)
    np.testing.assert_allclose(scaled["node_display_m"], one["node_reference_m"]+100*one["displacement_m"])
    for key in ("temperature_k", "ip_stress_pa", "ip_elastic_strain_engineering"):
        np.testing.assert_array_equal(one[key], scaled[key])
    csv = review.export_csv(tmp_path/"exports")
    assert "temperature_k" in (csv/"nodes.csv").read_text().splitlines()[0]
    assert "elastic_engineering_strain_xx" in (csv/"integration-points.csv").read_text().splitlines()[0]
    assert json.loads((csv/"summary.json").read_text())["thermal_report_sha256"] == review._case.thermal_report_sha256
    pv = pytest.importorskip("pyvista")
    out = review.export_vtu(tmp_path/"checked.vtu")
    grid = pv.read(out)
    np.testing.assert_allclose(grid["temperature_k"], one["temperature_k"])
    np.testing.assert_allclose(grid.cell_data["ip_elastic_strain_engineering_xx_yy_zz_xy_yz_zx"], one["ip_elastic_strain_engineering"].reshape(-1,24))
    for target in (folder, folder/"nested"):
        with pytest.raises(CaseError): review.export_csv(target)
    with pytest.raises(CaseError): review.export_vtu(out)
    report = json.loads((folder/"run.json").read_text());report["new_note"] = "changed"
    seal_run(folder, report)
    with pytest.raises(CaseError, match="changed since review"): review.export_csv(tmp_path/"changed")


@pytest.mark.parametrize("change", ["temperature", "mesh", "partition", "thermal_identity", "source", "missing_source", "extra", "deck", "stress", "energy", "limit", "check", "report_check", "completed"])
def test_resealed_tampering_refused(tmp_path, change):
    root = tmp_path/"archive";shutil.copytree(FIXTURE, root)
    report = json.loads((root/"run.json").read_text())
    if change in {"temperature", "mesh", "partition", "thermal_identity"}:
        p=root/"request.json";data=json.loads(p.read_text())
        if change == "temperature": data["temperature_k"][0] += 1
        elif change == "mesh": data["mesh"]["nodes"][0][0] += .001
        elif change == "partition": data["bodies"][0]["elements"].pop()
        else: data["thermal_report_sha256"] = "0"*64
        p.write_text(json.dumps(data))
    elif change == "source": (root/"thermal-source.zip").write_bytes(b"bad zip")
    elif change == "missing_source": (root/"thermal-source.zip").unlink()
    elif change == "extra": (root/"unbound.txt").write_text("extra")
    elif change == "deck": (root/"native/model.inp").write_text("*HEADING\nchanged\n")
    elif change in {"stress", "energy", "limit", "check"}:
        p=root/"result.json";data=json.loads(p.read_text())
        if change == "stress": data["ip_stress_pa"][0][0][0] += 1000
        elif change == "energy": data["strain_energy_j"] += .001
        elif change == "limit": data["error_limits"]["constitutive_stress_pa"] *= 2
        else: data["checks"]["constitutive_stress_pa"] += .01;report["checks"] = data["checks"]
        p.write_text(json.dumps(data))
    elif change == "report_check": report["checks"]["constitutive_stress_pa"] += .01
    else: report["native_solver_completed"] = False
    if change != "extra": seal_run(root, report)
    with pytest.raises((CaseError, SolveError, ValueError)): read_thermoelastic_run(root)


@pytest.mark.parametrize("change", ["temperature", "coordinates", "face_region", "provenance", "body_name", "element_order", "bond", "report"])
def test_exact_source_binding(change):
    source = read_thermal_solid_run(THERMAL)
    settings, *_ = benchmark_setup(source["case"], "gradient_composite_coarse")
    c = prepare_thermoelastic_case(THERMAL, settings)
    report = (THERMAL/"run.json").read_bytes()
    if change == "temperature": c.temperature_k[0] += 1e-8
    elif change == "coordinates": c.mesh.nodes[0] = (1.,2.,3.)
    elif change == "face_region": c.mesh.face_regions.pop("xmin")
    elif change == "provenance": c.mesh.provenance["changed"] = True
    elif change == "body_name": c.bodies[0].name = "changed"
    elif change == "element_order": c.bodies[0].elements.reverse()
    elif change == "bond": c.bonds.clear()
    else: report += b" "
    with pytest.raises(CaseError, match="differs"): validate_thermal_transfer(c, source, report)


@pytest.mark.parametrize("name", ["../escape", "/absolute", "C:/escape", "native/../../escape", "a\\b", "a//b"])
def test_embedded_source_path_refusal(tmp_path, name):
    c = ThermoelasticCase.model_validate_json((FIXTURE/"request.json").read_text())
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as z: z.writestr(name, b"payload")
    with pytest.raises(CaseError): read_thermal_source(stream.getvalue(), c)
    assert not (tmp_path/"escape").exists()


@pytest.mark.parametrize("kind", ["link", "compressed", "duplicate", "too_many", "truncated"])
def test_embedded_source_bounds(kind):
    c = ThermoelasticCase.model_validate_json((FIXTURE/"request.json").read_text())
    stream=io.BytesIO()
    with zipfile.ZipFile(stream, "w") as z:
        if kind == "link":
            info=zipfile.ZipInfo("run.json");info.external_attr=(stat.S_IFLNK|0o777)<<16;z.writestr(info,b"target")
        elif kind == "compressed": z.writestr("run.json", b"{}", compress_type=zipfile.ZIP_DEFLATED)
        elif kind == "duplicate":
            z.writestr("run.json",b"{}")
            with pytest.warns(UserWarning): z.writestr("run.json",b"{}")
        else:
            for n in range(66 if kind == "too_many" else 1): z.writestr(f"data{n}.json",b"{}")
    data=stream.getvalue()
    if kind == "truncated": data=data[:-10]
    with pytest.raises(CaseError): read_thermal_source(data,c)


def test_replay_math_roundoff_does_not_change_native_fields_or_allow_corruption():
    from anvil.thermoelastic_replay import same_thermoelastic_result
    loaded=read_thermoelastic_run(FIXTURE)
    c,raw,result=loaded["case"],loaded["raw"],loaded["result"]
    stored=deepcopy(result)
    stored["errors"]["constitutive_stress_pa"] += 1e-7
    stored["checks"]["constitutive_stress_pa"] = stored["errors"]["constitutive_stress_pa"]/stored["error_limits"]["constitutive_stress_pa"]
    assert same_thermoelastic_result(c,raw,result,stored)
    for key in ("temperature_k","displacement_m","ip_stress_pa"):
        bad=deepcopy(result)
        if key=="temperature_k":bad[key][0]+=1
        elif key=="displacement_m":bad[key][0][0]+=1e-6
        else:bad[key][0][0][0]+=1000
        assert not same_thermoelastic_result(c,raw,result,bad)
