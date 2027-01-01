"""A 10 mm slab with two films. Analytic, ANVIL, CalculiX and Elmer fields."""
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


def slab(order):
    x = .01*np.array([[0., 0., 0.], [1., 0., 0.], [1., 1., 0.], [0., 1., 0.],
                      [0., 0., 1.], [1., 0., 1.], [1., 1., 1.], [0., 1., 1.]])
    t = np.array([[0, 1, 2, 6], [0, 2, 3, 6], [0, 3, 7, 6], [0, 7, 4, 6], [0, 4, 5, 6], [0, 5, 1, 6]])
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


def elmer(executable, root):
    from .thermal_solid_meshing import ThermalBarRequest, run_thermal_bar
    from .thermal_solid_archives import read_thermal_solid_run
    request = ThermalBarRequest.model_validate(dict(kind="thermal_bar",
        segments=[dict(name="slab", length_m=.01, conductivity_w_mk=20.)],
        width_m=.01, height_m=.01, mesh_size_m=.004,
        boundaries=[dict(kind="convection", region=side, coefficient_w_m2k=2000., ambient_temperature_k=k)
                    for side, k in (("xmin", 300.), ("xmax", 330.))]))
    path = run_thermal_bar(request, root, executable=executable)
    archive = read_thermal_solid_run(path)
    return compare(np.asarray(archive["case"].mesh.nodes)[:, 0], np.array(archive["result"]["temperature_k"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ccx", type=Path)
    parser.add_argument("--elmer", type=Path)
    parser.add_argument("--runs", type=Path, default=Path("runs"))
    args = parser.parse_args()
    report = {}
    for order in (4, 10):
        v = slab(order)
        t, _, _, balance = next(solve(v, Environment.model_validate(inputs()), lambda _: None))
        report[f"C3D{order}"] = dict(compare(v["x"][:, 0], t), balance=balance)
    if args.ccx:
        report["CalculiX"] = ccx(args.ccx)
    if args.elmer:
        report["Elmer"] = elmer(args.elmer, args.runs)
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
