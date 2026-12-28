"""Fresh Elmer-to-CalculiX references with separate analytical displacement/stress."""

import numpy as np
from .models import CaseError
from .solids import SolidSupport
from .thermal_solid_meshing import ThermalBarRequest, run_thermal_bar
from .thermal_solid_archives import read_thermal_solid_run
from .thermal_solid_native import elmer_executable
from .calculix import calculix_executable
from .thermoelastic_solids import ThermoelasticSetup, prepare_thermoelastic_case, solve_thermoelastic
from .thermoelastic_archives import read_thermoelastic_run
from .engineering_runs import new_run, seal_run


def benchmark_setup(thermal, name):
    """Reference definitions: no assembled stiffness or native result feeds the oracle."""
    mesh = thermal.mesh
    x = np.asarray(mesh.nodes)
    alpha, reference, young, nu = 1e-5, 300., 70e9, .3
    materials = [dict(name=b.name, material=dict(name=b.name+" elastic", young_modulus_pa=young, poisson_ratio=nu), expansion_per_k=alpha)
                 for b in thermal.bodies]
    corner = lambda xyz: int(np.argmin(np.linalg.norm(x-np.asarray(xyz), axis=1)))
    supports = [dict(node=corner((0, 0, 0)), dofs=[2, 3]), dict(node=corner((0, .02, 0)), dofs=[3])]
    regions = [dict(region="xmin", dofs=[1])]
    surface = []
    if name == "contraction":
        alpha = -1e-5
        materials[0]["expansion_per_k"] = alpha
    if name == "no_expansion":
        alpha = 0.
        materials[0]["expansion_per_k"] = 0.
    if name == "isothermal":
        reference = 350.
    stress = np.zeros((len(mesh.tetrahedra), 4, 6))
    displacement = alpha*(350-reference)*x
    interface_force = None
    if name == "fully_constrained":
        regions = [dict(region=region, dofs=[1, 2, 3]) for region in ("xmin", "xmax", "ymin", "ymax", "zmin", "zmax")]
        supports = []
        displacement = np.zeros_like(x)
        stress[:, :, :3] = -young*alpha*(350-reference)/(1-2*nu)
    elif name in {"axial_loaded", "no_expansion"}:
        force, sigma = 1000., 1000./(.02*.02)
        surface = [dict(region="xmax", total_force_n=[force, 0, 0])]
        displacement[:, 0] += sigma/young*x[:, 0]
        displacement[:, 1:] -= nu*sigma/young*x[:, 1:]
        stress[:, :, 0] = sigma
    elif name == "composite_axial_fixed":
        for i, material in enumerate(materials):
            material["material"].update(young_modulus_pa=[70e9, 210e9][i], poisson_ratio=0.)
        regions.append(dict(region="xmax", dofs=[1]))
        sigma = -alpha*50*.1/(.04/70e9+.06/210e9)
        displacement[:, 0] = (alpha*50+sigma/70e9)*np.minimum(x[:, 0], .04)+(alpha*50+sigma/210e9)*np.maximum(x[:, 0]-.04, 0)
        stress[:, :, 0] = sigma
        interface_force = sigma*.02**2
    elif name.startswith("gradient_composite"):
        reference = 3600/11
        for i, material in enumerate(materials):
            material.update(expansion_per_k=[1e-5, 4e-5][i])
            material["material"].update(young_modulus_pa=[70e9, 210e9][i])
        regions = []
        supports = [dict(node=corner((0, 0, 0)), dofs=[1, 2, 3]),
                    dict(node=corner((.1, 0, 0)), dofs=[2, 3]), dict(node=corner((0, .02, 0)), dofs=[3])]
        # alpha_left/k_left == alpha_right/k_right and Tref is the interface
        # temperature: thermal strain is one global linear function of x.
        slope = -1e-5*(100/(.04/10+.06/40))/10
        displacement = np.column_stack((.5*slope*((x[:, 0]-.04)**2-x[:, 1]**2-x[:, 2]**2-.04**2),
            slope*(x[:, 0]-.04)*x[:, 1], slope*(x[:, 0]-.04)*x[:, 2]))
        interface_force = 0.
    setup = ThermoelasticSetup(name="027 "+name, reference_temperature_k=reference, materials=materials,
        supports=supports, support_regions=regions, surface_loads=surface)
    return setup, displacement, stress, interface_force


def thermoelastic_acceptance(root="runs", *, executable=None, elmer=None):
    base = ThermalBarRequest.model_validate(dict(segments=[dict(name="solid", length_m=.1, conductivity_w_mk=20)],
        width_m=.02, height_m=.02, mesh_size_m=.015,
        boundaries=[dict(kind="temperature", region=r, temperature_k=350) for r in ("xmin", "xmax")]))
    folder = new_run(base, root, "thermoelastic-acceptance")
    report = dict(kind="thermoelastic_solid_acceptance", passed=False, status="failed", benchmarks=[])
    try:
        try:
            ccx, heat = calculix_executable(executable), elmer_executable(elmer)
        except (ValueError, OSError) as exc:
            report.update(status="native_unavailable", error=str(exc))
            return folder, report
        sources = {}
        for name in ("uniform_free", "contraction", "fully_constrained", "axial_loaded", "no_expansion", "isothermal",
                     "composite_axial_fixed", "gradient_composite_coarse", "gradient_composite_fine"):
            source_name = "uniform" if name in {"uniform_free", "contraction", "fully_constrained", "axial_loaded", "no_expansion", "isothermal"} else name
            if source_name not in sources:
                data = base.model_dump()
                if source_name != "uniform":
                    data["segments"] = [dict(name="left", length_m=.04, conductivity_w_mk=10),
                                        dict(name="right", length_m=.06, conductivity_w_mk=40)]
                if name.startswith("gradient_composite"):
                    data["boundaries"] = [dict(kind="temperature", region="xmin", temperature_k=400),
                                          dict(kind="temperature", region="xmax", temperature_k=300)]
                if name.endswith("fine"):
                    data["mesh_size_m"] = .01
                sources[source_name] = run_thermal_bar(ThermalBarRequest.model_validate(data), folder, executable=heat)
            source = sources[source_name]
            thermal = read_thermal_solid_run(source)
            setup, displacement, stress, interface_force = benchmark_setup(thermal["case"], name)
            case = prepare_thermoelastic_case(source, setup)
            path = solve_thermoelastic(case, source, folder, executable=ccx)
            checked = read_thermoelastic_run(path)
            result = checked["result"]
            du = float(np.max(abs(np.asarray(result["displacement_m"])-displacement)))
            ds = float(np.max(abs(np.asarray(result["ip_stress_pa"])-stress)))
            u_limit = 1e-10+2e-5*float(np.max(abs(displacement)))
            s_limit = 2.+2e-5*float(np.max(abs(stress)))
            df = 0. if interface_force is None else abs(result["bonds"][0]["force_on_a_n"][0]-interface_force)
            f_limit = 1e-4+2e-5*abs(interface_force or 0.)
            report["benchmarks"].append(dict(name=name, directory=path.relative_to(folder).as_posix(),
                thermal_directory=source.relative_to(folder).as_posix(), elements=len(case.mesh.tetrahedra),
                maximum_displacement_error_m=du, displacement_limit_m=u_limit,
                maximum_stress_error_pa=ds, stress_limit_pa=s_limit, interface_force_error_n=df, interface_force_limit_n=f_limit,
                calculix_sha256=checked["report"]["executable_sha256"], elmer_sha256=thermal["report"]["executable_sha256"],
                passed=result["passed"] and du <= u_limit and ds <= s_limit and df <= f_limit))
        report["refinement_passed"] = report["benchmarks"][-1]["elements"] > report["benchmarks"][-2]["elements"]
        report["passed"] = report["refinement_passed"] and all(b["passed"] for b in report["benchmarks"])
        report["status"] = "benchmarks_passed" if report["passed"] else "benchmarks_failed"
    except Exception as exc:
        report["error"] = str(exc)
        if hasattr(exc, "directory"):
            report["failed_directory"] = str(exc.directory)
    finally:
        seal_run(folder, report)
    return folder, report
