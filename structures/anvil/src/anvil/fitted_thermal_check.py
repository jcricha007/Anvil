"""Check a two-film slab and the retained two-material Elmer wall against exact solutions."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import numpy as np
from scipy import sparse

from .fitted_environment import Environment, solve
from .fitted_quadratic import elevate


def slab(order, divisions=1):
    x = .01*np.array([[0., 0., 0.], [1., 0., 0.], [1., 1., 0.], [0., 1., 0.],
                      [0., 0., 1.], [1., 0., 1.], [1., 1., 1.], [0., 1., 1.]])
    t = np.array([[0, 1, 2, 6], [0, 2, 3, 6], [0, 3, 7, 6], [0, 7, 4, 6], [0, 4, 5, 6], [0, 5, 1, 6]])
    if divisions > 1:
        if divisions > 16:
            raise ValueError("Use at most 16 slab divisions.")
        vertices = np.indices((divisions,)*3).reshape(3, -1).T
        points = vertices[:, None, :]+np.rint(100*x).astype(int)
        x, indices = np.unique(points.reshape(-1, 3), axis=0, return_inverse=True)
        x = x*.01/divisions
        t = indices.reshape(-1, 8)[:, t].reshape(-1, 4)
    if order == 10:
        x, t = elevate(x, t)
    data = dict(bodies=[dict(name="Slab", start=0, end=len(x), first=0, stop=len(t))],
                audit=dict(connectors=[]))
    ops = (dict(Slab=SimpleNamespace(name="test", density_kg_m3=1000.)),
           sparse.csr_matrix((0, len(x))), np.zeros(0))
    return dict(x=x, cells=t, preview=dict(data=data), operators=ops)


def inputs():
    return dict(reference_k=300., sink_k={}, heat_w={}, conductance_w_k={}, steps=0, step_s=1.,
        properties=dict(Slab=dict(material="test", source="synthetic", conductivity_w_mk=20.,
                                   heat_capacity_j_kgk=1000., expansion_per_k=1.e-5)), curves={},
        surfaces=[dict(member="Slab", normal=normal, position_mm=position, ambient_k=ambient,
                       film_w_m2k=2000., emissivity=0.) for normal, position, ambient in
                  [("-X", 0., 300.), ("+X", 10., 330.)]])


def compare(x, t):
    if t.shape != (len(x),) or not np.isfinite(t).all():
        raise ValueError("Invalid reference field.")
    error = float(np.max(abs(t-(310.+1000.*x))))
    if error > .001:
        raise ValueError(f"Slab temperature error {error:g} K exceeds 0.001 K.")
    return dict(max_error_k=error, min_k=float(t.min()), max_k=float(t.max()))


def ccx(executable):
    from .fitted_crosscheck import calculix_executable
    from .mystran_native import _execute
    exe = calculix_executable(executable)
    solver = sha256(exe.read_bytes()).hexdigest()
    with TemporaryDirectory(prefix="film-") as tmp:
        folder = Path(tmp)
        deck = folder/"film.inp"
        deck.write_bytes(DECK.encode("ascii"))
        _execute([str(exe), "film"], folder, 120, "ccx", solver_name="CalculiX", cancel_event=None)
        log = (folder/"ccx.stdout.log").read_text(errors="replace")
        if ("CalculiX Version 2.23," not in log or "Job finished" not in log or "*ERROR" in log.upper()
                or "*WARNING" in log.upper() or solver != sha256(exe.read_bytes()).hexdigest()
                or deck.read_bytes() != DECK.encode("ascii")):
            raise ValueError("Check the CalculiX version, deck and convergence log.")
        lines = (folder/"film.dat").read_text().strip().splitlines()
        starts = [i for i, line in enumerate(lines) if "temperatures for set NALL" in line]
        if len(starts) != 1 or float(lines[starts[0]].split()[-1]) != 1.:
            raise ValueError("Expected a single converged end-of-step temperature table.")
        values = np.loadtxt(lines[starts[0]+1:])
        if values.shape != (8, 2) or not np.array_equal(
                values[:, 0], np.arange(1, 9)):
            raise ValueError("Incomplete slab output.")
        return dict(compare(slab(4)["x"][:, 0], values[:, 1]), solver_sha256=solver,
                    deck_sha256=sha256(deck.read_bytes()).hexdigest())


def elmer_request():
    from .thermal_solid_meshing import ThermalBarRequest
    return ThermalBarRequest.model_validate(dict(kind="thermal_bar",
        segments=[dict(name="slab", length_m=.01, conductivity_w_mk=20.)],
        width_m=.01, height_m=.01, mesh_size_m=.004,
        boundaries=[dict(kind="convection", region=side, coefficient_w_m2k=2000., ambient_temperature_k=k)
                    for side, k in (("xmin", 300.), ("xmax", 330.))]))


def export_elmer(root):
    """Build and seal inputs with Gmsh. This step cannot establish solver agreement."""
    from .io import case_digest, read_utf8_text
    from .thermal_solids import SolidThermalCase
    from .thermal_solid_meshing import mesh_thermal_bar, validate_thermal_bar_case
    from .thermal_solid_native import export_thermal_solid_input
    request = elmer_request()
    mesh = mesh_thermal_bar(request, root)
    case = SolidThermalCase.model_validate_json(read_utf8_text(mesh/"case.json"))
    validate_thermal_bar_case(request, case)
    path = export_thermal_solid_input(case, root)
    return dict(directory=str(path), case_sha256=case_digest(case), nodes=len(case.mesh.nodes),
                elements=len(case.mesh.tetrahedra), status="export_only", native_solver_executed=False)


def elmer_field(case, temperature):
    from .thermal_solid_meshing import validate_thermal_bar_case
    validate_thermal_bar_case(elmer_request(), case)
    return compare(np.asarray(case.mesh.nodes)[:, 0], np.asarray(temperature))


def read_elmer(path, expected=None):
    from .io import case_digest
    from .thermal_solid_archives import read_thermal_solid_run
    archive = read_thermal_solid_run(path)
    if expected is not None and case_digest(archive["case"]) != expected:
        raise ValueError("Completed Elmer solve uses a different slab mesh or recipe.")
    field = elmer_field(archive["case"], archive["result"]["temperature_k"])
    return dict(field, directory=str(archive["directory"]), case_sha256=case_digest(archive["case"]),
                solver_sha256=archive["report"]["executable_sha256"], native_solver_executed=True)


def elmer(executable, root):
    from .thermal_solid_meshing import run_thermal_bar
    return read_elmer(run_thermal_bar(elmer_request(), root, executable=executable))


def composite(path):
    """Reassemble the native mesh with ANVIL's installed steady conduction kernel."""
    from .fitted_heat import _conduction, _temperatures
    from .thermal_solid_archives import read_thermal_solid_run
    archive = read_thermal_solid_run(path)
    if archive["report"]["request_sha256"] != "bb150d71060bbf6187e89aa5a4e9db664b281762a5eee49bc65404ca8ca5a157":
        raise ValueError("Select the retained composite wall with its original material and mesh identity.")
    case = archive["case"]
    x, cells = np.asarray(case.mesh.nodes), np.asarray(case.mesh.tetrahedra)
    n = len(x)
    blocks = []
    # Assemble each material on its own node numbering. The scatter ties the common
    # nodes exactly, without a fitted joint conductance or a penalty spring.
    for body in case.bodies:
        indices = cells[body.elements]
        nodes, local = np.unique(indices, return_inverse=True)
        count = len(nodes)
        part = dict(name=body.name, start=0, end=count, first=0, stop=len(indices))
        card = SimpleNamespace(name=body.name, density_kg_m3=1.)
        view = dict(x=x[nodes], cells=local.reshape(indices.shape),
                    preview=dict(data=dict(bodies=[part], audit=dict(connectors=[]))),
                    operators=({body.name: card}, sparse.csr_matrix((0, count)), np.zeros(0)))
        # Density and heat capacity drop out of this steady, zero-generation case.
        prop = SimpleNamespace(material=body.name, source="retained wall",
                               conductivity_w_mk=body.conductivity_w_mk, heat_capacity_j_kgk=1.)
        settings = SimpleNamespace(properties={body.name: prop}, sink_k={}, heat_w={}, conductance_w_k={})
        h = _conduction(view, settings)[0].tocoo()
        blocks.append(sparse.coo_matrix((h.data, (nodes[h.row], nodes[h.col])), shape=(n, n)).tocsr())
    coordinate = x[:, 0]
    sink = np.zeros(n)
    sink[np.abs(coordinate) < 1.e-10] = 400.
    sink[np.abs(coordinate-.1) < 1.e-10] = 300.
    steady = SimpleNamespace(reference_k=300., steps=0)
    field, balance = next(_temperatures(blocks[0]+blocks[1], sparse.csr_matrix((n, n)),
                                       np.zeros(n), sink, steady))
    # Independent series resistance for 40 mm at k=10 and 60 mm at k=40.
    flux = 100./(.04/10.+.06/40.)
    exact = 400.-flux*(np.minimum(coordinate, .04)/10.+np.maximum(coordinate-.04, 0.)/40.)
    reference = np.asarray(archive["result"]["temperature_k"])
    errors = dict(anvil_vs_elmer=float(np.max(abs(field-reference))),
                  anvil_vs_exact=float(np.max(abs(field-exact))),
                  elmer_vs_exact=float(np.max(abs(reference-exact))))
    interface = archive["result"]["interfaces"][0]
    incoming = [float((h@(field-300.))[interface["nodes"]].sum()) for h in blocks]
    native = [interface["heat_into_a_w"], interface["heat_into_b_w"]]
    expected = flux*.02**2
    if (not all(np.isfinite(v) and v <= .001 for v in errors.values())
            or not np.allclose([incoming, native], [-expected, expected], rtol=0, atol=1.e-6)):
        raise ValueError("Composite temperatures or signed interface heat disagree.")
    return dict(max_error_k=errors, nodes=n, elements=len(cells), closure_w=balance["closure_w"],
                heat_into_members_w=dict(anvil=incoming, elmer=native, exact=[-expected, expected]),
                case_sha256=archive["report"]["request_sha256"], solver_sha256=archive["report"]["executable_sha256"],
                source="retained Elmer 26.2 composite wall", fresh_elmer_run=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ccx", type=Path)
    parser.add_argument("--prepared", type=Path, help="Verify an exported slab and reuse its exact mesh")
    parser.add_argument("--case-sha256", help="Expected prepared case fingerprint")
    parser.add_argument("--benchmarks", action="store_true", help="Check transient films and nonlinear radiation")
    parser.add_argument("--composite", type=Path, help="Compare the retained Elmer 26.2 two-material wall")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--elmer", type=Path, help="Run ElmerSolver 26.2 and verify the completed archive")
    action.add_argument("--export-elmer", action="store_true", help="Mesh and seal solver inputs only")
    action.add_argument("--read-elmer", type=Path, help="Verify a completed ANVIL Elmer slab archive")
    parser.add_argument("--runs", type=Path, default=Path("runs"))
    args = parser.parse_args()
    if bool(args.prepared) != bool(args.case_sha256) or (args.export_elmer and args.prepared):
        parser.error("Use --prepared and --case-sha256 together, separately from --export-elmer.")
    report = {}
    for order in (4, 10):
        v = slab(order)
        t, _, _, balance = next(solve(v, Environment.model_validate(inputs()), lambda _: None))
        report[f"C3D{order}"] = dict(compare(v["x"][:, 0], t), balance=balance)
    if args.ccx:
        report["CalculiX"] = ccx(args.ccx)
    if args.composite:
        report["Composite wall"] = composite(args.composite)
    if args.benchmarks:
        from .fitted_thermal_reference import benchmarks
        report["Independent solutions"] = benchmarks()
    if args.prepared:
        from .fitted_thermal_reference import prepared
        case = prepared(args.prepared, args.case_sha256)
        report["Prepared slab"] = dict(case_sha256=args.case_sha256, status="inputs_verified")
    if args.elmer:
        if args.prepared:
            from .thermal_solid_native import solve_thermal_solid
            if args.runs.resolve().is_relative_to(args.prepared.resolve()):
                parser.error("Write native results outside the prepared input folder.")
            run = solve_thermal_solid(case, args.runs, executable=args.elmer)
            report["Elmer"] = read_elmer(run, args.case_sha256)
        else:
            report["Elmer"] = elmer(args.elmer, args.runs)
    elif args.export_elmer:
        report["Elmer inputs"] = export_elmer(args.runs)
    elif args.read_elmer:
        report["Elmer"] = read_elmer(args.read_elmer, args.case_sha256)
    print(json.dumps(report, allow_nan=False, indent=2))


DECK = """*HEADING
Convection slab verification
*NODE,NSET=NALL
1,0.,0.,0.
2,0.01,0.,0.
3,0.01,0.01,0.
4,0.,0.01,0.
5,0.,0.,0.01
6,0.01,0.,0.01
7,0.01,0.01,0.01
8,0.,0.01,0.01
*ELEMENT,TYPE=DC3D8,ELSET=SLAB
1,1,2,3,4,5,6,7,8
*MATERIAL,NAME=ALLOY
*CONDUCTIVITY
20.
*SOLID SECTION,ELSET=SLAB,MATERIAL=ALLOY
*INITIAL CONDITIONS,TYPE=TEMPERATURE
NALL,300.
*STEP
*HEAT TRANSFER,STEADY STATE
1.,1.
*FILM
1,F6,300.,2000.
1,F4,330.,2000.
*NODE PRINT,NSET=NALL
NT
*END STEP
"""


if __name__ == "__main__":
    main()
