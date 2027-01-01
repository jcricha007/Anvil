"""The print contract is tested without a HELIX installation."""
from hashlib import sha256
import json
from types import SimpleNamespace

import pytest

from anvil.printed_cad import read_printed, mesh_request, verify_mesh


def fixture(folder):
    row = dict(name="Wing.Web", mode="Parametric CAD", file="HELIX-Wing-Web.step",
               volume_mm3=1000., solid_mm3=2700., mass_kg=.001,
               cg_m=[.15, .05, 0.], inertia_kg_m2=[[2.e-7,0,0],[0,2.e-7,0],[0,0,2.e-7]],
               profile=dict(density=1000., line=.45, outer=.42, inner=.45, layer=.2,
                            filament="PLA", infill=15., pattern="grid", walls=2))
    payload = json.dumps(row, sort_keys=True, separators=(",", ":")).encode()
    raw = b"ISO-10303-21;\n/* HELIX_PRINT_V1 "+sha256(payload).hexdigest().encode()+b" */\n"
    (folder/row["file"]).write_bytes(raw)
    row["sha256"] = sha256(raw).hexdigest()
    data = dict(format="helix-printed-cad", version=1, units="mm", frame="aircraft",
                parts=[row], selected={key:row[key] for key in ("mass_kg", "cg_m", "inertia_kg_m2")})
    (folder/"printed.json").write_text(json.dumps(data))
    return data


def test_read_and_mesh(tmp_path, monkeypatch):
    fixture(tmp_path)
    row = read_printed(tmp_path)["Wing.Web"]
    request = mesh_request(row)
    assert request.mesh_size_m == pytest.approx(.00042)
    assert request.cad_mesh_profile == "thin_features"
    mesh = SimpleNamespace(provenance=dict(cad_sha256=row["sha256"], geometry=request.model_dump(),
                                           cad_volume_m3=1e-6, mesh_volume_m3=1.01e-6))
    mesh.nodes = [(0., 0., 0.), (.3, .1, .2)]
    monkeypatch.setattr("anvil.printed_cad.mesh_properties",
                        lambda mesh, density: dict(volume_m3=1.01e-6, mass_kg=.00101, cg_m=row["cg_m"]))
    assert verify_mesh(mesh, row) == pytest.approx(.00101)
    assert mesh.provenance["displacement_verification"] == "calculix-dat-rounding-intervals"
    mesh.provenance["mesh_volume_m3"] *= 2
    with pytest.raises(ValueError, match="volume"):
        verify_mesh(mesh, row)


def test_print_verification_preserves_raw_error_and_rejects_bad_strain(tmp_path):
    from anvil.solid_results import solid_result
    from anvil.calculix import read_native_solid
    from anvil.solids import SolidCase
    from pathlib import Path
    root = Path(__file__).parent/"fixtures/solid_native"
    case = SolidCase.model_validate_json((root/"request.json").read_text())
    row = fixture(tmp_path)["parts"][0]
    from anvil.printed_cad import mesh_properties
    props = mesh_properties(case.mesh, row["profile"]["density"])
    v = props["volume_m3"]
    row.update(cg_m=props["cg_m"], volume_mm3=v*1e9)
    case.mesh.provenance.update(cad_sha256=row["sha256"], geometry={"step_units": "mm"},
                                cad_volume_m3=v, mesh_volume_m3=v)
    verify_mesh(case.mesh, row)
    raw = read_native_solid(case, root/"native")
    result = solid_result(case, raw)
    assert result["passed"] and "kinematic_raw_relative" in result["precision_diagnostics"]
    raw["ip_strain_tensor"][0][0][0] += .01
    assert not solid_result(case, raw)["passed"]


@pytest.mark.parametrize("change", ["units", "density", "stale", "cg", "path", "duplicate", "tensor"])
def test_reject_stale_or_invalid(tmp_path, change):
    data = fixture(tmp_path)
    row = data["parts"][0]
    if change == "units":
        data["units"] = "m"
    if change == "density":
        row["profile"]["density"] = 1100.
    if change == "stale":
        (tmp_path/row["file"]).write_bytes(b"new")
    if change == "cg":
        data["selected"]["cg_m"] = [0., 0., 0.]
    if change == "path":
        row["file"] = "../other.step"
    if change == "duplicate":
        data["parts"].append(row)
    if change == "tensor":
        data["selected"]["inertia_kg_m2"] = [[0.]*3]*3
    (tmp_path/"printed.json").write_text(json.dumps(data))
    with pytest.raises(ValueError):
        read_printed(tmp_path)
