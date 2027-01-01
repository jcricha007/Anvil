"""CalculiX 2.23 adapter using qualified PyCCX 0.2.0 deck/result helpers.

Execution is owned by ANVIL's bounded native runner. PyCCX's optional simulation
runner and six-component von Mises helper are deliberately not used.
"""

import json, math, os, re
from importlib.metadata import version, PackageNotFoundError
from pathlib import Path
import numpy as np
from .solids import SolidCase, applied_forces
from .models import CaseError, SolveError
from .io import write_json_record, case_digest
from .engineering_runs import new_run, seal_run
from .mystran_native import _execute, _hash, _text, NativeCheckError

from .native_workspace import native_workspace as _native_workspace

CCX_VERSION = "2.23"
PYCCX_VERSION = "0.2.0"
CHECK_TOLERANCE = 2e-4


def require_pyccx():
    try:
        if version("PyCCX") != PYCCX_VERSION:
            raise CaseError("Install the qualified PyCCX==0.2.0 version.")
    except PackageNotFoundError as exc:
        raise CaseError(
            "Install ANVIL with the solids extra to use PyCCX/CalculiX."
        ) from exc


def render_solid_deck(case, *, stiffness_pa=None):
    c = SolidCase.model_validate(case)
    require_pyccx()
    from pyccx.core import NodeSet, ElementSet
    from pyccx.results import NodalResult, ElementResult

    lines = ["*HEADING", "ANVIL SI linear static solid - m N Pa", "*NODE"]
    lines += [
        str(i + 1) + ", " + ", ".join(format(v, ".12e") for v in row)
        for i, row in enumerate(c.mesh.nodes)
    ]
    lines += ["*ELEMENT, TYPE=C3D10, ELSET=BODY"]
    lines += [
        str(i + 1) + ", " + ", ".join(str(v + 1) for v in row)
        for i, row in enumerate(c.mesh.tetrahedra)
    ]
    lines += [
        NodeSet("ALLN", range(1, len(c.mesh.nodes) + 1)).writeInput(),
        ElementSet("ALLE", range(1, len(c.mesh.tetrahedra) + 1)).writeInput(),
    ]
    if stiffness_pa is None:
        lines += [
            "*MATERIAL, NAME=ISOTROPIC",
            "*ELASTIC",
            f"{c.material.young_modulus_pa:.12e}, {c.material.poisson_ratio:.12e}",
            "*SOLID SECTION, ELSET=BODY, MATERIAL=ISOTROPIC",
        ]
    else:
        # CalculiX *ELASTIC, TYPE=ANISO uses upper triangle by column
        # in 11,22,33,12,13,23 order. ANVIL uses 12,23,31 for shear.
        order = [0, 1, 2, 3, 5, 4]
        def assign(matrix, material, elset):
            values = [matrix[i, j] for k, j in enumerate(order) for i in order[:k+1]]
            lines.extend([f"*MATERIAL, NAME={material}", "*ELASTIC, TYPE=ANISO"])
            lines.extend(", ".join(f"{v:.12e}" for v in values[i:i+8]) for i in (0, 8, 16))
            lines.append(f"*SOLID SECTION, ELSET={elset}, MATERIAL={material}")

        if stiffness_pa.shape == (6, 6):
            assign(stiffness_pa, "PRINT", "BODY")
        elif stiffness_pa.shape == (len(c.mesh.tetrahedra), 6, 6):
            groups, index = np.unique(stiffness_pa, axis=0, return_inverse=True)
            if len(groups) > 180:
                raise CaseError("Too many print orientations.")
            for i, matrix in enumerate(groups):
                ids = np.flatnonzero(index == i) + 1
                name = f"ROAD{i}"
                lines.append(f"*ELSET, ELSET={name}")
                lines.extend(", ".join(map(str, ids[j:j+16])) for j in range(0, len(ids), 16))
                assign(matrix, f"PRINT{i}", name)
        else:
            raise CaseError("Expected a constant stiffness or one matrix per tetrahedron.")
    lines.append("*BOUNDARY")
    lines += [f"{s.node+1}, {d}, {d}, 0" for s in c.supports for d in s.dofs]
    lines += ["*STEP", "*STATIC", "1., 1., 1.e-6, 1."]
    # Quadratic consistent surface forces include negative/zero corner weights.
    loads = applied_forces(c, include_pressure=False)
    if np.any(loads):
        lines += ["*CLOAD"] + [
            f"{i+1}, {d+1}, {value:.12e}"
            for i, row in enumerate(loads)
            for d, value in enumerate(row)
            if value != 0
        ]
    pressure_by_face = {}
    for load in c.surface_loads:
        for pair in c.mesh.face_regions[load.region]:
            pressure_by_face[pair] = pressure_by_face.get(pair, 0.0) + load.pressure_pa
    pressure = [f"{e+1}, P{f}, {p:.12e}" for (e, f), p in pressure_by_face.items() if p]

    if pressure:
        lines += ["*DLOAD"] + pressure
    nr = NodalResult()
    nr.reactionForce = True
    nr.cauchyStress = True
    printed = NodalResult("ALLN")
    printed.reactionForce = True
    er = ElementResult("ALLE")
    er.cauchyStress = True
    lines += [
        nr.writeInput(),
        printed.writeInput().replace(", ,", ",").replace(",,", ","),
        er.writeInput(),
        "*EL PRINT, ELSET=ALLE",
        "E, ENER",
        "*END STEP",
    ]
    return "\n".join(lines) + "\n"


def calculix_executable(path=None):
    selected = path or os.environ.get("ANVIL_CALCULIX_EXECUTABLE")
    if not selected:
        raise CaseError(
            "Select CalculiX 2.23 with --executable or ANVIL_CALCULIX_EXECUTABLE."
        )
    p = Path(selected).expanduser().resolve(strict=True)
    if (
        not p.is_file()
        or (os.name == "nt" and p.suffix.lower() != ".exe")
        or (os.name != "nt" and not os.access(p, os.X_OK))
    ):
        raise CaseError("CalculiX must be a native executable file.")
    return p


def export_solid_input(case, root="runs"):
    c = SolidCase.model_validate(case)
    deck = render_solid_deck(c)
    folder = new_run(c, root, "calculix-input")
    (folder / "model.inp").write_bytes(deck.encode("ascii"))
    seal_run(
        folder,
        {
            "kind": "solid_input",
            "passed": False,
            "status": "export_only",
            "native_solver_executed": False,
            "request_sha256": case_digest(c),
            "pyccx_version": PYCCX_VERSION,
        },
    )
    return folder


def solve_solid(case, root="runs", *, executable=None, timeout_s=120, cancel_event=None):
    from .solid_results import solid_result

    c = SolidCase.model_validate(case)
    deck = render_solid_deck(c)
    return _solve_static(c, root, deck=deck, check_result=solid_result,
                         executable=executable, timeout_s=timeout_s, cancel_event=cancel_event)


def _solve_static(c, root, *, deck, check_result, kind="solid_run", prefix="solid",
                  executable=None, timeout_s=120, cancel_event=None, prepare_run=None):
    """Shared bounded native execution; callers validate their own case contract."""
    from . import __version__

    if not math.isfinite(timeout_s) or not 0 < timeout_s <= 3600:
        raise CaseError("Timeout must be in (0, 3600] seconds.")
    binary = calculix_executable(executable)
    folder = new_run(c, root, prefix)
    work = folder / "native"
    work.mkdir()
    report = {
        "schema_version": "1.0",
        "kind": kind,
        "backend": "calculix",
        "backend_version": CCX_VERSION,
        "pyccx_version": PYCCX_VERSION,
        "application_version": __version__,
        "request_sha256": case_digest(c),
        "executable_sha256": _hash(binary),
        "timeout_s": timeout_s,
        "tolerance_relative": CHECK_TOLERANCE,
        "native_solver_executed": False,
        "native_solver_completed": False,
        "passed": False,
        "status": "failed",
    }
    try:
        if prepare_run is not None:
            prepare_run(folder)
        with _native_workspace(work, report) as execution:
            (execution / "model.inp").write_bytes(deck.encode("ascii"))
            _execute(
                [str(binary), "-v"],
                execution,
                min(timeout_s, 10),
                "version",
                solver_name="CalculiX",
                allowed_exit_codes=(0, 201),
                cancel_event=cancel_event,
            )
            if not re.search(
                r"\bVersion\s+2\.23\b", _text(execution / "version.stdout.log")
            ):
                raise SolveError("This adapter requires CalculiX 2.23.")

            def started():
                report["native_solver_executed"] = True

            _execute(
                [str(binary), "-i", "model"],
                execution,
                timeout_s,
                "solve",
                on_start=started,
                cancel_event=cancel_event,
                solver_name="CalculiX",
            )
            log = _text(execution / "solve.stdout.log")
            if "*ERROR" in log.upper() or "Job finished" not in log:
                raise SolveError("CalculiX did not report a completed error-free job.")
            if _hash(binary) != report["executable_sha256"]:
                raise SolveError("Native executable changed during static analysis.")
            report["native_solver_completed"] = True
        raw = read_native_solid(c, work)
        (folder / "native-results.json").write_text(
            json.dumps(raw, separators=(',', ':'), allow_nan=False) + "\n", encoding="utf-8"
        )
        result = check_result(c, raw)
        (folder / "result.json").write_text(
            json.dumps(result, separators=(',', ':'), allow_nan=False) + "\n", encoding="utf-8"
        )
        # Derived JSON can exceed the native process budget even when the
        # solver output itself was bounded. Never publish such a run as passed.
        from .mystran_native import MAX_FILE_BYTES, MAX_WORK_BYTES

        sizes = [p.stat().st_size for p in folder.rglob("*") if p.is_file()]
        if any(size > MAX_FILE_BYTES for size in sizes) or sum(sizes) > MAX_WORK_BYTES:
            raise SolveError("Completed static archive exceeds the output budget.")
        report.update(
            checks=result["checks"],
            passed=result["passed"],
            status=(
                "physical_checks_passed"
                if result["passed"]
                else "physical_checks_failed"
            ),
        )
        if not result["passed"]:
            raise SolveError(
                "Native solid solution failed physical consistency checks."
            )
        return folder
    except Exception as exc:
        report["error"] = str(exc)
        raise NativeCheckError(str(exc), folder) from exc
    finally:
        seal_run(folder, report)


def _frd_topology(text):
    """Read long-ASCII C3D10 topology without PyCCX 0.2.0's I5 ID truncation.

    CGX result format: header (1X,'-1',I10,3I5), connectivity (1X,'-2',10I10).
    PyCCX's element-header reader loses the leading digit at element 10000.
    """
    lines = iter(text.split('1PSTEP', 1)[0].splitlines())
    for line in lines:
        if line[:6].strip() == '3C': break
    else: raise SolveError('Missing FRD topology header.')
    fields = line.split()
    if len(fields) != 3 or fields[0] != '3C' or fields[-1] != '1':
        raise SolveError('Expected long-ASCII FRD topology.')
    count = int(fields[1])
    if not 1 <= count <= 75000: raise SolveError('FRD element budget exceeded.')
    ids, types, connectivity = [], [], []
    for line in lines:
        if line.strip() == '-3':
            if len(ids) != count or any(len(row) != 10 for row in connectivity):
                raise SolveError('Incomplete FRD topology.')
            return ids, types, connectivity
        try:
            if line[:3] == ' -1' and len(line.rstrip()) == 28:
                if connectivity and len(connectivity[-1]) != 10: raise ValueError('incomplete connectivity')
                eid = int(line[3:13]); kind = int(line[13:18])
                int(line[18:23]); int(line[23:28])
                if eid != len(ids)+1 or kind != 6 or len(ids) >= count: raise ValueError('unexpected element')
                ids.append(eid); types.append(kind); connectivity.append([])
            elif line[:3] == ' -2' and connectivity:
                payload = line[3:]
                if len(payload) % 10: raise ValueError('truncated node field')
                connectivity[-1].extend(int(payload[i:i+10]) for i in range(0, len(payload), 10))
                if len(connectivity[-1]) > 10 or min(connectivity[-1]) < 1: raise ValueError('invalid connectivity')
            else: raise ValueError('unexpected record')
        except ValueError as exc:
            raise SolveError('Malformed C3D10 FRD topology.') from exc
    raise SolveError('Unterminated FRD topology.')


def _dat_displacement_roundoff(token):
    """Half of the printed decimal unit, from native 2.23 E13.6 output."""
    match = re.fullmatch(r'[-+]?\d\.\d{6}[ED]([-+]?\d+)', token)
    if match is None: raise SolveError('Unsupported native displacement precision.')
    if float(token.replace('D', 'E')) == 0: return 0.
    return .5*10.**(int(match[1])-6)


def read_native_solid(case, work, *, checkpoint=lambda: None):
    """Read native FRD/IP stresses through PyCCX; high-precision nodal DAT for checks.

    Upstream DAT stress order differs from FRD: DAT is xx,yy,zz,xy,xz,yz.
    ANVIL always stores xx,yy,zz,xy,yz,zx. FRD contours are averaged/extrapolated.
    """
    checkpoint()
    require_pyccx()
    from pyccx.results import ResultProcessor

    work = Path(work)
    frd = _text(work / "model.frd")
    checkpoint()
    dat = _text(work / "model.dat")
    checkpoint()
    # Guard PyCCX's search-for-first-data loop against truncated/malformed FRD.
    chunks = frd.split("1PSTEP")
    if (
        len(chunks) not in (4, 5)
        or any(" -1" not in chunk or " -3" not in chunk for chunk in chunks[1:])
        or not frd.rstrip().endswith("9999")
    ):
        raise SolveError("Incomplete or unsupported single-step FRD output.")
    parser = ResultProcessor(str(work / "model"))
    checkpoint()
    parser.read()
    checkpoint()
    if parser.numIncrements != 1:
        raise SolveError("Expected one linear static increment.")
    inc = parser.lastIncrement()
    n = len(case.mesh.nodes)
    nt = len(case.mesh.tetrahedra)
    ids, xyz = parser.nodes
    if not np.array_equal(ids, np.arange(1, n + 1)) or not np.allclose(
        xyz, case.mesh.nodes, atol=0, rtol=6e-6
    ):
        raise SolveError("FRD nodes do not match the input mesh.")
    eids, types, connect = _frd_topology(frd)
    # FRD type 6 is a ten-node tetrahedron; FRD ordering follows CCX.
    if (
        eids != list(range(1, nt + 1))
        or set(types) != {6}
        or connect != (np.asarray(case.mesh.tetrahedra) + 1).tolist()
    ):
        raise SolveError("FRD topology does not match the C3D10 model.")
    stress = np.asarray(inc["stress"])
    if stress.shape != (n, 7) or not np.array_equal(stress[:, 0], np.arange(1, n + 1)):
        raise SolveError("Missing/duplicate FRD nodal stresses.")
    ip = np.asarray(inc["elStress"])
    if ip.shape != (nt * 4, 8):
        raise SolveError("Expected four integration-point stresses per C3D10.")
    keys = [(int(row[0]), int(row[1])) for row in ip]
    if sorted(keys) != [(e, p) for e in range(1, nt + 1) for p in range(1, 5)]:
        raise SolveError("Missing/duplicate native integration points.")
    ip = ip[np.lexsort((ip[:, 1], ip[:, 0]))]
    ipstress = ip[:, [2, 3, 4, 5, 7, 6]].reshape(nt, 4, 6)
    sections = {}
    rounding = []
    interval_check = case.mesh.provenance.get('displacement_verification') == 'calculix-dat-rounding-intervals'
    active = None
    headers = {
        "displacements": "displacement_m",
        "forces": "native_force_n",
        "strains": "ip_strain_tensor",
        "internal energy density": "ip_energy_density_j_m3",
    }
    for i, line in enumerate(dat.splitlines()):
        if i % 1024 == 0:
            checkpoint()
        text = line.strip()
        found = next((v for k, v in headers.items() if text.startswith(k + " (")), None)
        if found:
            if found in sections:
                raise SolveError("Duplicate native DAT section.")
            sections[found] = []
            active = found
            continue
        if not text:
            continue
        if text[0].isdigit() and active:
            try:
                sections[active].append(
                    [float(v.replace("D", "E")) for v in text.split()]
                )
                if active == 'displacement_m' and interval_check:
                    rounding.append([_dat_displacement_roundoff(token) for token in text.split()[1:]])
            except ValueError as exc:
                raise SolveError("Invalid DAT number.") from exc
        else:
            active = None
    result = {
        "nodal_stress_pa": stress[:, 1:].tolist(),
        "ip_stress_pa": ipstress.tolist(),
    }
    if interval_check: result['displacement_roundoff_m'] = rounding
    for key in ["displacement_m", "native_force_n"]:
        rows = np.asarray(sections.get(key, []))
        if rows.shape != (n, 4) or not np.array_equal(rows[:, 0], np.arange(1, n + 1)):
            raise SolveError("Incomplete DAT " + key)
        result[key] = rows[:, 1:].tolist()
    for key, width in [("ip_strain_tensor", 8), ("ip_energy_density_j_m3", 3)]:
        rows = np.asarray(sections.get(key, []))
        if rows.shape != (nt * 4, width) or not np.array_equal(rows[:, :2], ip[:, :2]):
            raise SolveError("Incomplete DAT " + key)
        value = rows[:, [2, 3, 4, 5, 7, 6]] if width == 8 else rows[:, 2]
        result[key] = value.reshape((nt, 4, 6) if width == 8 else (nt, 4)).tolist()
    if not all(np.isfinite(np.asarray(v)).all() for v in result.values()):
        raise SolveError("Non-finite native results.")
    checkpoint()
    return result
