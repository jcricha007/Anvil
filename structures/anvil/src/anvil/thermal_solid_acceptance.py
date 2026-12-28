"""Fresh Elmer slab, composite-wall, source, flux and convection references."""

import numpy as np
from .thermal_solid_meshing import ThermalBarRequest, run_thermal_bar
from .thermal_solid_native import elmer_executable
from .thermal_solid_archives import read_thermal_solid_run
from .engineering_runs import new_run, seal_run


def thermal_solid_acceptance(root="runs", *, executable=None):
    composite = dict(kind="thermal_bar", segments=[dict(name="left",length_m=.04,conductivity_w_mk=10),
        dict(name="right",length_m=.06,conductivity_w_mk=40)],width_m=.02,height_m=.02,mesh_size_m=.015,
        boundaries=[dict(kind="temperature",region="xmin",temperature_k=400),dict(kind="temperature",region="xmax",temperature_k=300)])
    base = ThermalBarRequest.model_validate(composite)
    folder = new_run(base, root, "thermal-solid-acceptance")
    report = dict(kind="thermal_solid_acceptance",passed=False,status="failed",benchmarks=[])
    try:
        try:
            binary = elmer_executable(executable)
        except (ValueError,OSError) as exc:
            report.update(status="native_unavailable",error=str(exc))
            return folder,report
        for name in ["composite_coarse","composite_fine","slab","body_source","inward_flux","convection_only","uniform"]:
            data = base.model_dump()
            if name == "composite_fine": data["mesh_size_m"] = .01
            elif name == "slab": data["segments"] = [dict(name="slab",length_m=.1,conductivity_w_mk=20)]
            elif name in {"body_source","convection_only","uniform"}:
                for s in data["segments"]:
                    s.update(conductivity_w_mk=20,heat_source_w_m3=0 if name == "uniform" else 1e5)
                data["boundaries"] = ([dict(kind="temperature",region=r,temperature_k=300) for r in ("xmin","xmax")]
                    if name == "body_source" else [dict(kind="convection",region=r,coefficient_w_m2k=100,ambient_temperature_k=300) for r in ("xmin","xmax")])
            elif name == "inward_flux":
                data["segments"] = [dict(name="slab",length_m=.1,conductivity_w_mk=20)]
                data["boundaries"] = [dict(kind="temperature",region="xmin",temperature_k=300),
                                      dict(kind="heat_flux",region="xmax",inward_flux_w_m2=10000)]
            request = ThermalBarRequest.model_validate(data)
            path = run_thermal_bar(request, folder, executable=binary)
            loaded = read_thermal_solid_run(path)
            c,r = loaded["case"],loaded["result"]
            x = np.asarray(c.mesh.nodes)[:,0]
            ipx = np.asarray(r["ip_position_m"])[:,:,0]
            if name.startswith("composite"):
                density = 100/(.04/10+.06/40)
                expected_T = 400-density*(np.minimum(x,.04)/10+np.maximum(x-.04,0)/40)
                expected_q = np.full_like(ipx,density)
                interface_error = abs(r["interfaces"][0]["heat_into_a_w"]+density*.02**2)
            elif name == "slab":
                expected_T, expected_q, interface_error = 400-1000*x, np.full_like(ipx,20000), 0.
            elif name in {"body_source","convection_only"}:
                surface_T = 300 if name == "body_source" else 350
                expected_T = surface_T+1e5/(2*20)*x*(.1-x)
                expected_q = 1e5*(ipx-.05)
                # Source contributions at interface nodes must be removed from
                # the recovered interface heat rate: q(.04)=-1000 W/m².
                interface_error = abs(r["interfaces"][0]["heat_into_a_w"]-.4)
            elif name == "inward_flux":
                expected_T, expected_q, interface_error = 300+500*x, np.full_like(ipx,-10000), 0.
            else:
                expected_T, expected_q = np.full_like(x,300), np.zeros_like(ipx)
                interface_error = abs(r["interfaces"][0]["heat_into_a_w"])
            temperature_error = float(np.max(abs(np.asarray(r["temperature_k"])-expected_T)))
            flux = np.asarray(r["ip_heat_flux_w_m2"])
            flux_error = float(max(np.max(abs(flux[:,:,0]-expected_q)),np.max(abs(flux[:,:,1:]))))
            passed = r["passed"] and temperature_error <= 1e-5 and flux_error <= .01 and interface_error <= 1e-5
            report["benchmarks"].append(dict(name=name,directory=path.relative_to(folder).as_posix(),
                passed=passed,elements=len(c.mesh.tetrahedra),maximum_temperature_error_k=temperature_error,
                maximum_flux_error_w_m2=flux_error,interface_heat_error_w=interface_error,
                executable_sha256=loaded["report"]["executable_sha256"]))
        report["refinement_passed"] = report["benchmarks"][1]["elements"] > report["benchmarks"][0]["elements"]
        report["passed"] = report["refinement_passed"] and all(b["passed"] for b in report["benchmarks"])
        report["status"] = "benchmarks_passed" if report["passed"] else "benchmarks_failed"
    except Exception as exc:
        report["error"] = str(exc)
    finally:
        seal_run(folder,report)
    return folder,report
