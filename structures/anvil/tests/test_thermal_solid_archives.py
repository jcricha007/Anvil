"""Native replay, full high-order topology, resealed tampering and export isolation."""

import csv
import json
import math
from pathlib import Path
import shutil
import xml.etree.ElementTree as ET
import numpy as np
import pytest
from anvil.thermal_solid_archives import read_thermal_solid_run, export_thermal_solid_csv, export_thermal_solid_vtu
from anvil.thermal_solid_native import read_solid_temperature
from anvil.thermal_solid_review import ThermalSolidReview, scene_meshes
from anvil.engineering_runs import seal_run
from anvil.models import CaseError, SolveError

FIXTURE = Path(__file__).parent / "fixtures/thermal_solid_native/composite"


@pytest.mark.parametrize("mutation",["native","result","interface","material","mesh","sif","completion","fatal","status","checks","inventory","extra","linked","path"])
def test_tampering_even_when_resealed(tmp_path,mutation):
    root = tmp_path/"archive"
    shutil.copytree(FIXTURE,root)
    r = json.loads((root/"run.json").read_text())
    if mutation == "native": (root/r["temperature_file"]).write_bytes(b"truncated")
    elif mutation in {"result","interface"}:
        data = json.loads((root/"result.json").read_text())
        if mutation == "result": data["temperature_k"][0] += 1
        else: data["interfaces"][0]["heat_into_a_w"] *= 2
        (root/"result.json").write_text(json.dumps(data))
    elif mutation == "material":
        from anvil.thermal_solids import SolidThermalCase
        from anvil.io import case_digest
        data = json.loads((root/"request.json").read_text())
        data["bodies"][1]["conductivity_w_mk"] *= 2
        r["request_sha256"] = case_digest(SolidThermalCase.model_validate(data))
        (root/"request.json").write_text(json.dumps(data))
    elif mutation == "mesh": (root/"native/mesh/mesh.nodes").write_text("changed")
    elif mutation == "sif": (root/"native/case.sif").write_text("changed")
    elif mutation in {"completion","fatal"}:
        p = root/"native/solve.stdout.log"
        p.write_text(p.read_text().replace("Elmer Solver: ALL DONE","unfinished") if mutation == "completion" else p.read_text()+"\nERROR:: heat equation failed\n")
    elif mutation == "status": r["native_solver_completed"] = False
    elif mutation == "checks": r["checks"]["free_heat_residual_w"] = 1
    elif mutation == "inventory": del r["files"][r["temperature_file"]]
    elif mutation == "extra": (root/"unlisted.txt").write_text("extra")
    elif mutation == "path": r["temperature_file"] = ["bad"]
    else:
        p = root/r["temperature_file"]
        external = tmp_path/"outside.vtu";p.rename(external)
        try: p.symlink_to(external)
        except OSError: pytest.skip("Platform disallows symbolic links")
    if mutation not in {"inventory","extra","linked"}: seal_run(root,r)
    else: (root/"run.json").write_text(json.dumps(r))
    with pytest.raises((CaseError,SolveError)): read_thermal_solid_run(root)


def ascii_vtu(case,temperatures,path,permute=True):
    """Independent full-precision writer to exercise output node/cell reorder."""
    nn,ne = len(case.mesh.nodes),len(case.mesh.tetrahedra)
    order = np.arange(nn)[::-1] if permute else np.arange(nn)
    inverse = np.argsort(order)
    root = ET.Element("VTKFile",type="UnstructuredGrid",byte_order="LittleEndian")
    p = ET.SubElement(ET.SubElement(root,"UnstructuredGrid"),"Piece",NumberOfPoints=str(nn),NumberOfCells=str(ne))
    def array(parent,data,**attrs):
        el = ET.SubElement(parent,"DataArray",format="ascii",**attrs)
        el.text = " ".join(format(float(v),".17g") for v in np.asarray(data).ravel())
    array(ET.SubElement(p,"Points"),np.asarray(case.mesh.nodes)[order],type="Float64",NumberOfComponents="3")
    array(ET.SubElement(p,"PointData"),np.asarray(temperatures)[order],Name="temperature",type="Float64")
    cells = ET.SubElement(p,"Cells")
    array(cells,inverse[np.asarray(case.mesh.tetrahedra)][::-1],Name="connectivity",type="Int32")
    array(cells,np.arange(1,ne+1)*10,Name="offsets",type="Int32")
    array(cells,np.full(ne,24),Name="types",type="Int32")
    ET.ElementTree(root).write(path)
    return root


@pytest.mark.parametrize("mutation",["none","mid_edge","coordinates","missing","duplicate","nonfinite","offsets","doctype"])
def test_complete_topology_and_reordered_nodes(tmp_path,mutation):
    loaded = read_thermal_solid_run(FIXTURE)
    c,r = loaded["case"],loaded["result"]
    path = tmp_path/"output.vtu"
    root = ascii_vtu(c,r["temperature_k"],path)
    if mutation == "mid_edge":
        a = root.find('.//Cells/DataArray[@Name="connectivity"]');tokens=a.text.split();tokens[8],tokens[9]=tokens[9],tokens[8];a.text=" ".join(tokens)
    elif mutation == "coordinates":
        a=root.find('.//Points/DataArray');a.text="1 "+" ".join(a.text.split()[1:])
    elif mutation == "missing": root.find('.//PointData').clear()
    elif mutation == "duplicate":
        p=root.find('.//PointData');p.append(ET.fromstring(ET.tostring(p[0])))
    elif mutation == "nonfinite": root.find('.//PointData/DataArray').text="nan"
    elif mutation == "offsets": root.find('.//Cells/DataArray[@Name="offsets"]').text="10"
    ET.ElementTree(root).write(path)
    if mutation == "doctype": path.write_bytes(b'<!DOCTYPE VTKFile []>'+path.read_bytes())
    if mutation == "none": np.testing.assert_array_equal(read_solid_temperature(path,c.mesh)["temperature_k"],r["temperature_k"])
    else:
        with pytest.raises(SolveError): read_solid_temperature(path,c.mesh)


@pytest.mark.parametrize("mutation",["truncated","offset","type","compressed"])
def test_raw_binary_bounds(tmp_path,mutation):
    loaded=read_thermal_solid_run(FIXTURE)
    raw=(FIXTURE/loaded["report"]["temperature_file"]).read_bytes()
    if mutation=="truncated": raw=raw[:-80]
    elif mutation=="offset": raw=raw.replace(b'offset="0"',b'offset="9"',1)
    elif mutation=="type": raw=raw.replace(b'type="Float64"',b'type="Float32"',1)
    else: raw=raw.replace(b'<VTKFile ',b'<VTKFile compressor="vtkZLibDataCompressor" ',1)
    path=tmp_path/"bad.vtu";path.write_bytes(raw)
    with pytest.raises(SolveError): read_solid_temperature(path,loaded["case"].mesh)


def test_replay_snapshot_exports_and_spatial_fields(tmp_path):
    loaded=read_thermal_solid_run(FIXTURE)
    assert loaded["result"]["passed"]
    review=ThermalSolidReview(FIXTURE)
    bodies=review.bodies;bodies[0]["conductivity_w_mk"]=1
    assert review.bodies[0]["conductivity_w_mk"]==10
    data=review.spatial_data();data["temperature_k"][:]=0
    assert min(review.spatial_data()["temperature_k"])==pytest.approx(300)
    output=review.export_csv(tmp_path)
    rows=list(csv.DictReader((output/"integration-points.csv").open()))
    assert len(rows)==4*review.element_count and {r["body"] for r in rows}=={"left","right"}
    rates=list(csv.DictReader((output/"interface-node-heat.csv").open()))
    assert sum(float(r["heat_into_a_w"]) for r in rates)==pytest.approx(-80/11)
    for target in [FIXTURE,FIXTURE/"exports"]:
        with pytest.raises(CaseError,match="outside"): review.export_csv(target)
    with pytest.raises(CaseError,match="changed"): export_thermal_solid_csv(FIXTURE,tmp_path,expected_report={})
    pv=pytest.importorskip("pyvista")
    path=review.export_vtu(tmp_path/"thermal.vtu")
    grid=pv.read(path)
    np.testing.assert_allclose(grid.cell_data["recovered_ip_heat_flux_w_m2_xyz"].reshape(-1,4,3),loaded["result"]["ip_heat_flux_w_m2"])
    np.testing.assert_array_equal(grid.cell_data["body_index_zero_based"],loaded["result"]["element_body_index"])
    with pytest.raises(CaseError,match="new"): review.export_vtu(path)
    grid,points=scene_meshes(review.spatial_data())
    assert grid.n_cells*4==points.n_points
    assert "ip_heat_flux_magnitude_w_m2" not in grid.point_data
    np.testing.assert_allclose(points["ip_heat_flux_magnitude_w_m2"],200000/11,atol=1e-4)


def test_changed_disk_refuses_export(tmp_path):
    root=tmp_path/"archive";shutil.copytree(FIXTURE,root)
    review=ThermalSolidReview(root)
    r=json.loads((root/"run.json").read_text());r["timeout_s"]=17
    (root/"run.json").write_text(json.dumps(r))
    with pytest.raises(CaseError,match="changed"):review.export_csv(tmp_path)


@pytest.mark.parametrize("arithmetic",["dot_product","jacobian_inverse"])
def test_replay_accepts_alternate_float64_flux_accumulation(tmp_path,arithmetic):
    """A correctly rounded sum differs from BLAS in cancelled components.

    The old scalar-only 1e-12 W/m² floor rejected these same-temperature fields
    when moving the Linux fixture to another CPU kernel or Windows build.
    """
    from anvil.beam_archives import _same
    from anvil.solids import GAUSS, gradients, shape

    root=tmp_path/"archive";shutil.copytree(FIXTURE,root)
    loaded=read_thermal_solid_run(root)
    c,r=loaded["case"],loaded["result"]
    temperature=np.asarray(r["temperature_k"])
    points=np.asarray(c.mesh.nodes)
    alternative=[]
    for e, row in enumerate(c.mesh.tetrahedra):
        nodes=list(row)
        delta=temperature[nodes]-temperature[nodes[0]]
        k=c.bodies[r["element_body_index"][e]].conductivity_w_mk
        element=[]
        for point in GAUSS:
            _,g,_=gradients(points[nodes],point)
            if arithmetic=="jacobian_inverse":
                # Independent scalar Jacobian accumulation and 3x3 cofactor
                # inverse exercise rounding in geometry as well as the dot.
                _,d=shape(point)
                jac=np.array([[math.fsum(points[nodes[n],i]*d[n,j] for n in range(10))
                               for j in range(3)] for i in range(3)])
                cofactors=np.array([np.cross(jac[1],jac[2]),np.cross(jac[2],jac[0]),np.cross(jac[0],jac[1])])
                determinant=math.fsum(jac[0,i]*cofactors[0,i] for i in range(3))
                inverse=cofactors.T/determinant
                g=np.array([[math.fsum(d[n,i]*inverse[i,j] for i in range(3))
                             for j in range(3)] for n in range(10)])
            element.append([-k*math.fsum(g[i,j]*delta[i] for i in range(10)) for j in range(3)])
        alternative.append(element)
    # This is a different summation of the actual gradient, not a looser solver
    # solution or a prescribed perturbation chosen to match the new tolerance.
    assert not _same(alternative,r["ip_heat_flux_w_m2"],absolute=1e-12)
    stored=json.loads((root/"result.json").read_text())
    stored["ip_heat_flux_w_m2"]=alternative
    (root/"result.json").write_text(json.dumps(stored))
    seal_run(root,loaded["report"])
    replay=read_thermal_solid_run(root)
    assert replay["result"]["passed"]
    assert replay["result"]["check_limits"]==r["check_limits"]
    np.testing.assert_array_equal(replay["result"]["temperature_k"],r["temperature_k"])
    np.testing.assert_array_equal(replay["result"]["ip_heat_flux_w_m2"],r["ip_heat_flux_w_m2"])
    # Exports still use the independently recomputed field, not saved roundoff.
    export=export_thermal_solid_csv(root,tmp_path/"exports")
    rows=list(csv.DictReader((export/"integration-points.csv").open()))
    np.testing.assert_array_equal([float(row["recovered_qy_w_m2"]) for row in rows],
        np.asarray(r["ip_heat_flux_w_m2"])[:,:,1].ravel())


@pytest.mark.parametrize("mutation",["transverse_flux","large_flux","flux_bool","flux_text","flux_shape",
                                    "body_heat","stored_check","report_check","check_limit"])
def test_roundoff_allowance_does_not_hide_corruption(tmp_path,mutation):
    root=tmp_path/"archive";shutil.copytree(FIXTURE,root)
    report=json.loads((root/"run.json").read_text())
    r=json.loads((root/"result.json").read_text())
    if mutation=="transverse_flux":r["ip_heat_flux_w_m2"][0][0][1]+=1e-6
    elif mutation=="large_flux":r["ip_heat_flux_w_m2"][0][0][1]=1e30
    elif mutation=="flux_bool":r["ip_heat_flux_w_m2"][0][0][1]=False
    elif mutation=="flux_text":r["ip_heat_flux_w_m2"][0][0][1]=str(r["ip_heat_flux_w_m2"][0][0][1])
    elif mutation=="flux_shape":r["ip_heat_flux_w_m2"][0][0].pop()
    elif mutation=="body_heat":r["bodies"][0]["generated_heat_w"]=1e-9
    elif mutation=="stored_check":r["checks"]["free_heat_residual_w"]+=1e-9
    elif mutation=="report_check":report["checks"]["free_heat_residual_w"]+=1e-9
    else:
        report["check_limits"]["free_heat_residual_w"]*=2
        r["check_limits"]["free_heat_residual_w"]*=2
    (root/"result.json").write_text(json.dumps(r))
    seal_run(root,report)
    with pytest.raises(CaseError,match="do not reproduce|does not reproduce"):
        read_thermal_solid_run(root)
