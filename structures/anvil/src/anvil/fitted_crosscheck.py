"""Reassemble the same installed solid problem in CalculiX using independent spring elements."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from .calculix import calculix_executable
from .mystran_native import _execute


def _deck(path, x, cells, bodies, materials, links, k, fixed, f):
    """One auxiliary node and three orthogonal grounded axial springs per sample.

    z = sqrt(k/k0) * H u, so 0.5*k0*|z|^2 = 0.5*k*|H u|^2.
    Only displacement DOFs enter the equations. The fixed offsets of auxiliary
    points define the linear spring axes and do not change the solid geometry.
    """
    fixed_set = set(fixed)
    with path.open("x", encoding="ascii", newline="\n") as fp:
        def line(s):
            fp.write(s+"\n")

        line("*HEADING\nANVIL installed assembly cross-check in SI\n*NODE,NSET=MEMBERS")
        for n, p in enumerate(x, 1):
            line(f"{n},"+",".join(f"{v:.13e}" for v in p))
        line("*NODE")
        for j in range(len(k)):
            n = len(x)+4*j+1
            line(f"{n},0.,0.,0.\n{n+1},1.,0.,0.\n{n+2},0.,1.,0.\n{n+3},0.,0.,1.")
        for j, b in enumerate(bodies):
            card = materials[b["name"]]
            line(f"*ELEMENT,TYPE=C3D{cells.shape[1]},ELSET=B{j}")
            for i in range(b["first"], b["stop"]):
                line(f"{i+1},"+",".join(str(v+1) for v in cells[i]))
            line(f"*MATERIAL,NAME=M{j}\n*ELASTIC\n{card.E_GPa*1.e9:.12e},{card.nu:.12e}")
            line(f"*SOLID SECTION,ELSET=B{j},MATERIAL=M{j}")
        line(f"*ELSET,ELSET=SOLIDS,GENERATE\n1,{len(cells)},1")
        line("*ELEMENT,TYPE=SPRINGA,ELSET=SPRINGS")
        for j in range(len(k)):
            n = len(x)+4*j+1
            for axis in (1, 2, 3):
                line(f"{len(cells)+3*j+axis},{n},{n+axis}")
        line("*SPRING,ELSET=SPRINGS\n\n1.e8\n*BOUNDARY")
        for i in fixed:
            line(f"{i+1},1,3")
        for j in range(len(k)):
            n = len(x)+4*j+1
            line(f"{n+1},1,3\n{n+2},1,3\n{n+3},1,3")
        for j, stiffness in enumerate(k):
            n = len(x)+4*j+1
            row = slice(links.indptr[j], links.indptr[j+1])
            scale = np.sqrt(stiffness/1.e8)
            terms = [(i+1, -w*scale) for i, w in zip(links.indices[row], links.data[row])
                     if i not in fixed_set and w]
            if not terms:
                line(f"*BOUNDARY\n{n},1,3")
                continue
            for axis in (1, 2, 3):
                line(f"*EQUATION\n{len(terms)+1}")
                data = [f"{n},{axis},1."]+[f"{i},{axis},{c:.13e}" for i, c in terms]
                for p in range(0, len(data), 4):
                    line(",".join(data[p:p+4]))
        line("*STEP\n*STATIC\n1.,1.,1.e-6,1.\n*CLOAD")
        for i, forces in enumerate(f, 1):
            for axis, value in enumerate(forces, 1):
                if value:
                    line(f"{i},{axis},{value:.13e}")
        line("*NODE PRINT,NSET=MEMBERS\nU\n*EL PRINT,ELSET=SOLIDS\nS\n*END STEP")


def _read_dat(path, nodes, elements, points=1):
    def rows(stream, title, count, columns, repeat=1):
        for line in stream:
            if title in line:
                break
        else:
            raise ValueError("Missing CalculiX table "+title)
        if next(stream, None) not in ("\n", "\r\n"):
            raise ValueError("Invalid CalculiX table header.")
        values = np.loadtxt(stream, max_rows=count, ndmin=2)
        if (values.shape != (count, columns) or not np.isfinite(values).all()
                or not np.array_equal(values[:, 0], np.repeat(np.arange(1, count//repeat+1), repeat))):
            raise ValueError("Invalid or incomplete CalculiX output.")
        return values[:, 1:]

    with path.open(encoding="ascii") as stream:
        u = rows(stream, "displacements (vx,vy,vz) for set MEMBERS", nodes, 4)
        values = rows(stream, "sxx,syy,szz,sxy,sxz,syz) for set SOLIDS", elements*points, 8, points)
        if not np.array_equal(values[:, 0], np.tile(np.arange(1, points+1), elements)) or stream.read().strip():
            raise ValueError("Expected every integration point of one static increment.")
    xx, yy, zz, xy, xz, yz = values[:, 1:].T
    vm = np.sqrt(((xx-yy)**2+(yy-zz)**2+(zz-xx)**2)*.5+3*(xy**2+xz**2+yz**2))
    return u, vm.reshape(elements, points).max(axis=1)


def difference(reference, alternate):
    if reference.shape != alternate.shape or not np.isfinite(alternate).all():
        raise ValueError("Incompatible solver fields.")
    def peak(v):
        return float(np.linalg.norm(v, axis=1).max() if v.ndim == 2 else np.abs(v).max())

    norm = float(np.linalg.norm(reference))
    if not np.isfinite(norm) or norm <= 0.:
        raise ValueError("Cannot normalize a zero or invalid field.")
    return dict(anvil_peak=peak(reference), calculix_peak=peak(alternate),
                relative_l2=float(np.linalg.norm(alternate-reference)/norm),
                max_error_over_peak=peak(alternate-reference)/peak(reference))


def run(view, *, executable=None, cancel=None):
    """Compare all physical nodes and elements after ANVIL has replayed a solution."""
    if not len(view["fixed"]):
        raise ValueError("The CalculiX cross-check requires physical restraints.")
    exe = calculix_executable(executable)
    solver = sha256(exe.read_bytes()).hexdigest()
    cards, links, stiffness = view["operators"]
    from .fitted_bearing import Connections
    if isinstance(links, Connections):
        raise ValueError("The CalculiX spring deck cannot represent floating pins or flexible equipment. Use Mesh, loads and energy.")
    x, cells = view["x"], view["cells"]
    points = 4 if cells.shape[1] == 10 else 1
    # The native runner enforces a 128 MiB cap on each file. Reject oversized
    # four-point listings before launching rather than silently dropping stresses.
    if points == 4 and len(x)*60+len(cells)*points*112 > 128*1024**2:
        raise ValueError("The complete CalculiX stress listing exceeds the worker budget. "
                         "Cross-check a smaller C3D10 model or run Mesh, loads and energy.")
    with TemporaryDirectory(prefix="anvil-installed-ccx-") as tmp:
        folder = Path(tmp)
        path = folder/"verify.inp"
        _deck(path, x, cells, view["preview"]["data"]["bodies"], cards, links, stiffness,
              view["fixed"], view["applied"])
        deck = sha256(path.read_bytes()).hexdigest()
        _execute([str(exe), "verify"], folder, 1100, "ccx", solver_name="CalculiX", cancel_event=cancel)
        log = (folder/"ccx.stdout.log").read_text(errors="replace")
        if ("CalculiX Version 2.23," not in log or "Job finished" not in log
                or "*ERROR" in log.upper() or "*WARNING" in log.upper()
                or sha256(exe.read_bytes()).hexdigest() != solver
                or sha256(path.read_bytes()).hexdigest() != deck):
            raise ValueError("Check the CalculiX 2.23 executable, warnings and deck integrity.")
        dat = folder/"verify.dat"
        u, vm = _read_dat(dat, len(x), len(cells), points)
        return dict(version="CalculiX 2.23", solver_sha256=solver, deck_sha256=deck,
                    results_sha256=sha256(dat.read_bytes()).hexdigest(),
                    displacement_m=difference(view["u"], u), von_mises_pa=difference(view["stress"], vm))
