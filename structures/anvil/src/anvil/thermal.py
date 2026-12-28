"""Native Elmer steady conduction and sequential plane-stress thermal expansion."""

from pathlib import Path
from typing import Literal
import json, math, os, re, xml.etree.ElementTree as ET
import numpy as np
from pydantic import Field, FiniteFloat, model_validator
from .models import Record, Material, CaseError, SolveError
from .mesh import MeshDefinition, mesh_components
from .structural import StructuralSupport
from .io import case_digest
from .engineering_runs import new_run, seal_run
from . import mystran_native as native

ELMER_VERSION = "26.2"
ELMER_SOURCE_COMMIT = "ab1ecf1b846f5f4e577434e6195153e3581304ed"


class TemperatureCondition(Record):
    region_kind: Literal["edges", "nodes"] = "edges"
    region: str
    temperature_k: FiniteFloat = Field(ge=0, le=10000)


class ThermalCase(Record):
    schema_version: Literal["1.0"] = "1.0"
    kind: Literal["steady_thermal"] = "steady_thermal"
    units: Literal["SI"] = "SI"
    name: str = Field(default="Steady thermal model", min_length=1, max_length=200)
    mesh: MeshDefinition
    conductivity_w_mk: FiniteFloat = Field(gt=0, le=1e6)
    heat_source_w_m3: FiniteFloat = Field(default=0, ge=-1e12, le=1e12)
    thickness_m: FiniteFloat = Field(default=0.005, gt=0, le=10)
    temperatures: list[TemperatureCondition] = Field(min_length=1)
    mechanical: bool = False
    material: Material = Field(
        default_factory=lambda: Material(young_modulus_pa=70e9, poisson_ratio=0.33)
    )
    expansion_per_k: FiniteFloat = Field(default=23e-6, ge=0, le=0.01)
    reference_temperature_k: FiniteFloat = Field(default=293.15, ge=0, le=10000)
    supports: list[StructuralSupport] = Field(default_factory=list)

    @model_validator(mode="after")
    def valid_thermal(self):
        if len(self.mesh.nodes) > 10000 or len(self.mesh.triangles) > 20000:
            raise ValueError("Thermal mesh exceeds the native budget.")
        prescribed = {}
        for bc in self.temperatures:
            groups = (
                self.mesh.edge_regions
                if bc.region_kind == "edges"
                else self.mesh.node_regions
            )
            if bc.region not in groups:
                raise ValueError("Unknown thermal boundary region.")
            ids = (
                sorted({n for edge in groups[bc.region] for n in edge})
                if bc.region_kind == "edges"
                else groups[bc.region]
            )
            for node in ids:
                if node in prescribed and prescribed[node] != bc.temperature_k:
                    raise ValueError(
                        "Conflicting temperature conditions at a shared node."
                    )
                prescribed[node] = bc.temperature_k
        _, components = mesh_components(self.mesh.nodes, self.mesh.triangles)
        if any(not set(nodes) & prescribed.keys() for nodes in components):
            raise ValueError("Every thermal component needs a temperature condition.")
        if self.mechanical:
            if not self.supports:
                raise ValueError(
                    "Thermal expansion analysis requires displacement supports."
                )
            xy = np.asarray(self.mesh.nodes)
            for nodes in components:
                rows = []
                centre = xy[nodes].mean(axis=0)
                span = max(float(np.ptp(xy[nodes], axis=0).max()), 1e-12)
                for s in self.supports:
                    if s.node >= len(xy) or any(d not in [1, 2] for d in s.dofs):
                        raise ValueError(
                            "Thermal/structural supports use known nodes and DOFs 1/2."
                        )
                    if s.node in nodes:
                        x, y = (xy[s.node] - centre) / span
                        rows.extend([1, 0, -y] if d == 1 else [0, 1, x] for d in s.dofs)
                if not rows or np.linalg.matrix_rank(rows) < 3:
                    raise ValueError(
                        "Thermal/structural supports must restrain rigid modes in every component."
                    )
        elif self.supports:
            raise ValueError(
                "Enable mechanical analysis before assigning displacement supports."
            )
        return self


def validated_thermal(request):
    return ThermalCase.model_validate(
        request.model_dump() if isinstance(request, ThermalCase) else request
    )


def write_elmer_input(request, folder):
    c = validated_thermal(request)
    folder = Path(folder)
    mesh = folder / "mesh"
    mesh.mkdir(parents=True, exist_ok=False)
    nodes = np.asarray(c.mesh.nodes)
    triangles = c.mesh.triangles
    edges = {}
    for eid, tri in enumerate(triangles, 1):
        for a, b in zip(tri, [tri[1], tri[2], tri[0]]):
            edges.setdefault(tuple(sorted((a, b))), []).append(eid)
    boundary = [
        (edge, parents[0]) for edge, parents in edges.items() if len(parents) == 1
    ]
    rows = []
    groups = {}
    bc_specs = []
    for bc in c.temperatures:
        key = (bc.region_kind, bc.region)
        if key not in groups:
            groups[key] = len(groups) + 1
        bc_specs.append((groups[key], f"Temperature = Real {bc.temperature_k:.17g}"))
    point_supports = {}
    if c.mechanical:
        for s in c.supports:
            point_supports.setdefault(s.node, set()).update(s.dofs)
    for node, dofs in point_supports.items():
        key = ("support", node)
        groups[key] = len(groups) + 1
        bc_specs.append(
            (
                groups[key],
                "\n  ".join(f"Displacement {d} = Real 0" for d in sorted(dofs)),
            )
        )
    # Boundary groups may overlap physically; temperature and structural BCs are
    # applied via separate entities sharing the same node IDs.
    for (kind, name), tag in groups.items():
        if kind == "edges":
            for a, b in c.mesh.edge_regions[name]:
                rows.append((tag, edges[tuple(sorted((a, b)))][0], 202, [a + 1, b + 1]))
        elif kind == "nodes":
            for n in c.mesh.node_regions[name]:
                rows.append((tag, 0, 101, [n + 1]))
        else:
            rows.append((tag, 0, 101, [name + 1]))
    # Unassigned boundary edges carry natural zero heat flux / zero traction.
    counts = {
        303: len(triangles),
        202: sum(r[2] == 202 for r in rows),
        101: sum(r[2] == 101 for r in rows),
    }
    counts = {k: v for k, v in counts.items() if v}
    (mesh / "mesh.header").write_text(
        f"{len(nodes)} {len(triangles)} {len(rows)}\n{len(counts)}\n"
        + "".join(f"{k} {v}\n" for k, v in counts.items()),
        encoding="ascii",
    )
    (mesh / "mesh.nodes").write_text(
        "".join(f"{i} -1 {x:.17g} {y:.17g} 0\n" for i, (x, y) in enumerate(nodes, 1)),
        encoding="ascii",
    )
    (mesh / "mesh.elements").write_text(
        "".join(
            f"{i} 1 303 " + " ".join(str(v + 1) for v in tri) + "\n"
            for i, tri in enumerate(triangles, 1)
        ),
        encoding="ascii",
    )
    (mesh / "mesh.boundary").write_text(
        "".join(
            f"{i} {tag} {parent} 0 {kind} " + " ".join(map(str, ids)) + "\n"
            for i, (tag, parent, kind, ids) in enumerate(rows, 1)
        ),
        encoding="ascii",
    )
    out_id = 3 if c.mechanical else 2
    active = "1 2 3" if c.mechanical else "1 2"
    text = f"""Header
  CHECK KEYWORDS Warn
  Mesh DB "." "mesh"
End
Simulation
  Coordinate System = Cartesian 2D
  Simulation Type = Steady State
  Steady State Max Iterations = 1
  Output Intervals = 1
End
Body 1
  Target Bodies(1) = 1
  Equation = 1
  Material = 1
  Body Force = 1
End
Equation 1
  Active Solvers({out_id}) = {active}
  Plane Stress = Logical True
End
Material 1
  Density = Real 1
  Heat Conductivity = Real {c.conductivity_w_mk:.17g}
  Youngs Modulus = Real {c.material.young_modulus_pa:.17g}
  Poisson Ratio = Real {c.material.poisson_ratio:.17g}
  Heat Expansion Coefficient = Real {c.expansion_per_k:.17g}
  Reference Temperature = Real {c.reference_temperature_k:.17g}
End
Body Force 1
  Heat Source = Real {c.heat_source_w_m3:.17g}
End
"""
    for sid, procedure, variable in [(1, "HeatSolve", "Temperature")] + (
        [(2, "StressSolve", "Displacement")] if c.mechanical else []
    ):
        text += f"""Solver {sid}
  Equation = "{variable}"
  Procedure = "{procedure}" "{'HeatSolver' if sid==1 else 'StressSolver'}"
  Variable = "{variable}"
  Variable DOFs = {1 if sid==1 else 2}
  Displace Mesh = Logical False
  Linear System Solver = Iterative
  Linear System Iterative Method = BiCGStab
  Linear System Preconditioning = ILU0
  Linear System Max Iterations = 10000
  Linear System Convergence Tolerance = 1.0e-12
  Linear System Abort Not Converged = Logical True
  Nonlinear System Max Iterations = 1
End
"""
    text += f"""Solver {out_id}
  Equation = ResultOutput
  Exec Solver = After Simulation
  Procedure = "ResultOutputSolve" "ResultOutputSolver"
  Output File Name = "solution"
  Vtu Format = Logical True
  Binary Output = Logical False
  Single Precision = Logical False
  Save Bulk Only = Logical True
  Scalar Field 1 = "Temperature"
End
"""
    if c.mechanical:
        text = text.replace(
            '  Scalar Field 1 = "Temperature"',
            '  Scalar Field 1 = "Temperature"\n  Vector Field 1 = "Displacement"',
        )
    for i, (tag, spec) in enumerate(bc_specs, 1):
        text += (
            f"Boundary Condition {i}\n  Target Boundaries(1) = {tag}\n  {spec}\nEnd\n"
        )
    (folder / "case.sif").write_text(text, encoding="ascii")
    return folder / "case.sif"


def read_thermal_vtu(path, mesh, *, mechanical=False):
    from .beam_archives import _bytes

    raw = _bytes(Path(path))
    if len(raw) > native.MAX_FILE_BYTES or b"<!DOCTYPE" in raw.upper():
        raise SolveError("Unsafe/oversized VTU output.")
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise SolveError("Invalid VTU XML.") from exc
    pieces = root.findall("./UnstructuredGrid/Piece")
    if len(pieces) != 1:
        raise SolveError("Expected one serial VTU piece.")
    p = pieces[0]
    arrays = {}

    def values(element):
        if element is None or element.get("format", "ascii").lower() != "ascii":
            raise SolveError("Expected ASCII VTU arrays.")
        a = np.fromstring(element.text or "", sep=" ")
        if not np.isfinite(a).all():
            raise SolveError("Nonfinite VTU array.")
        return a

    points = values(p.find("./Points/DataArray"))
    if len(points) != len(mesh.nodes) * 3:
        raise SolveError("VTU point count does not match the exported mesh.")
    xyz = points.reshape(-1, 3)
    xy = np.asarray(mesh.nodes)
    span = max(float(np.ptp(xy, axis=0).max()), 1e-12)
    # Coordinates bind potentially reordered native output to original node IDs.
    from scipy.spatial import cKDTree

    distances, indices = cKDTree(xyz).query(np.column_stack([xy, np.zeros(len(xy))]))
    if len(set(indices.tolist())) != len(xy) or np.max(distances) > span * 1e-9:
        raise SolveError("VTU coordinates do not match exported nodes.")
    for a in p.findall("./PointData/DataArray"):
        name = a.get("Name", "").lower()
        v = values(a)
        components = int(a.get("NumberOfComponents", "1"))
        if len(v) != len(xy) * components:
            raise SolveError("Incomplete VTU point field.")
        if name in arrays:
            raise SolveError("Duplicate VTU point field.")
        arrays[name] = v.reshape(len(xy), components)[indices]
    if "temperature" not in arrays or arrays["temperature"].shape[1] != 1:
        raise SolveError("VTU temperature field is missing.")
    # Bind the native topology as well as coordinates to the exported model.
    cells = {
        a.get("Name", "").lower(): values(a) for a in p.findall("./Cells/DataArray")
    }
    if not {"connectivity", "offsets", "types"} <= cells.keys():
        raise SolveError("VTU triangle topology is missing.")
    nt = len(mesh.triangles)
    if (
        not np.array_equal(cells["offsets"], np.arange(1, nt + 1) * 3)
        or not np.array_equal(cells["types"], np.full(nt, 5))
        or len(cells["connectivity"]) != nt * 3
    ):
        raise SolveError("VTU must contain the exported linear triangles only.")
    conn = cells["connectivity"]
    if (
        not np.array_equal(conn, conn.astype(int))
        or np.any(conn < 0)
        or np.any(conn >= len(xy))
    ):
        raise SolveError("Invalid native VTU connectivity.")
    inverse = np.argsort(indices)
    mapped = inverse[conn.astype(int)].reshape(-1, 3)
    if sorted(tuple(sorted(t)) for t in mapped) != sorted(
        tuple(sorted(t)) for t in mesh.triangles
    ):
        raise SolveError("VTU topology differs from exported mesh.")
    result = {"temperature_k": arrays["temperature"][:, 0].tolist()}
    if mechanical:
        if "displacement" not in arrays or arrays["displacement"].shape[1] not in [
            2,
            3,
        ]:
            raise SolveError("VTU displacement field is missing.")
        if (
            arrays["displacement"].shape[1] == 3
            and np.max(np.abs(arrays["displacement"][:, 2])) > 1e-12
        ):
            raise SolveError("Unexpected out-of-plane thermal displacement.")
        result["displacement_m"] = arrays["displacement"][:, :2].tolist()
    return result


def validate_thermal_result(request, data):
    c = validated_thermal(request)
    xy = np.asarray(c.mesh.nodes)
    T = np.asarray(data["temperature_k"], float)
    n = len(xy)
    if (
        T.shape != (n,)
        or not np.isfinite(T).all()
        or np.min(T) < 0
        or np.max(T) > 10000
    ):
        raise SolveError("Invalid native Kelvin field.")
    prescribed = {}
    for bc in c.temperatures:
        ids = (
            sorted({i for e in c.mesh.edge_regions[bc.region] for i in e})
            if bc.region_kind == "edges"
            else c.mesh.node_regions[bc.region]
        )
        prescribed.update({i: bc.temperature_k for i in ids})
    fixed = np.zeros(n, bool)
    fixed[list(prescribed)] = True
    internal = np.zeros(n)
    source = np.zeros(n)
    flux = []
    stress = []
    forces = np.zeros((n, 2))
    areas = []
    u = np.asarray(data.get("displacement_m", np.zeros((n, 2))), float)
    if u.shape != (n, 2) or not np.isfinite(u).all():
        raise SolveError("Invalid thermal displacement field.")
    E, nu = c.material.young_modulus_pa, c.material.poisson_ratio
    D = E / (1 - nu * nu) * np.array([[1, nu, 0], [nu, 1, 0], [0, 0, (1 - nu) / 2]])
    for tri in c.mesh.triangles:
        ids = list(tri)
        p = xy[ids]
        a, b = p[1] - p[0], p[2] - p[0]
        twice = a[0] * b[1] - a[1] * b[0]
        area = twice / 2
        areas.append(area)
        grad = (
            np.array(
                [
                    [p[1, 1] - p[2, 1], p[2, 1] - p[0, 1], p[0, 1] - p[1, 1]],
                    [p[2, 0] - p[1, 0], p[0, 0] - p[2, 0], p[1, 0] - p[0, 0]],
                ]
            )
            / twice
        )
        flux.append((-c.conductivity_w_mk * (grad @ (T[ids] - T[ids[0]]))).tolist())
        np.add.at(
            internal,
            ids,
            c.conductivity_w_mk
            * c.thickness_m
            * area
            * (grad.T @ grad @ (T[ids] - T[ids[0]])),
        )
        np.add.at(source, ids, c.heat_source_w_m3 * c.thickness_m * area / 3)
        if c.mechanical:
            B = np.zeros((3, 6))
            B[0, 0::2] = grad[0]
            B[1, 1::2] = grad[1]
            B[2, 0::2] = grad[1]
            B[2, 1::2] = grad[0]
            sigma = D @ (
                B @ u[ids].ravel()
                - c.expansion_per_k
                * (float(np.mean(T[ids])) - c.reference_temperature_k)
                * np.array([1, 1, 0])
            )
            stress.append(sigma.tolist())
            np.add.at(forces, ids, (c.thickness_m * area * (B.T @ sigma)).reshape(3, 2))
    residual = internal - source
    heat_scale = max(
        float(np.abs(internal).sum()),
        float(np.abs(source).sum()),
        c.conductivity_w_mk * c.thickness_m * float(np.ptp(T)),
        1e-20,
    )
    ts = max(float(np.max(np.abs(T))), 1)
    checks = {
        "temperature_bc_relative": max(abs(T[i] - v) for i, v in prescribed.items())
        / ts,
        "free_heat_residual_relative": (
            float(np.max(np.abs(residual[~fixed]))) / heat_scale
            if (~fixed).any()
            else 0
        ),
        "heat_balance_relative": abs(float(residual[fixed].sum() + source.sum()))
        / heat_scale,
    }
    if not c.heat_source_w_m3:
        checks["maximum_principle_relative"] = (
            max(
                0,
                float(T.max()) - max(prescribed.values()),
                min(prescribed.values()) - float(T.min()),
            )
            / ts
        )
    result = {
        "temperature_k": T.tolist(),
        "element_heat_flux_w_m2": flux,
        "thermal_reaction_w": np.where(fixed, residual, 0).tolist(),
    }
    if c.mechanical:
        supports = np.zeros((n, 2), bool)
        for s in c.supports:
            supports[s.node, np.array(s.dofs) - 1] = True
        span = max(float(np.ptp(xy, axis=0).max()), 1e-12)
        ds = max(
            float(np.max(np.abs(u))),
            c.expansion_per_k
            * max(float(np.max(np.abs(T - c.reference_temperature_k))), 1e-12)
            * span,
            1e-20,
        )
        fs = max(
            E
            * c.expansion_per_k
            * max(float(np.max(np.abs(T - c.reference_temperature_k))), 1e-12)
            * c.thickness_m
            * span,
            float(np.abs(forces).sum()),
            1e-20,
        )
        checks["free_mechanical_residual_relative"] = (
            float(np.max(np.abs(forces[~supports]))) / fs if (~supports).any() else 0
        )
        checks["fixed_displacement_relative"] = float(np.max(np.abs(u[supports]))) / ds
        if float(np.max(np.linalg.norm(u, axis=1))) > 0.05 * span:
            raise SolveError(
                "Thermal deformation exceeds the supported linear envelope."
            )
        result.update(
            displacement_m=u.tolist(),
            element_stress_pa=stress,
            reaction_n=np.where(supports, forces, 0).tolist(),
        )
    result["checks"] = checks
    return result


def solve_thermal(request, root="runs", *, executable=None, timeout_s=120):
    from . import __version__

    c = validated_thermal(request)
    if not math.isfinite(timeout_s) or not 0 < timeout_s <= 3600:
        raise CaseError("Timeout must be positive and at most 3600 seconds.")
    selected = executable or os.environ.get("ANVIL_ELMER_EXECUTABLE")
    if not selected:
        raise CaseError(
            "Select ElmerSolver with --executable or ANVIL_ELMER_EXECUTABLE."
        )
    binary = Path(selected).expanduser().resolve(strict=True)
    if binary.is_dir():
        raise CaseError(
            "ElmerSolver path points to a folder. Select the full path ending in ElmerSolver.exe on Windows."
        )
    if (
        not binary.is_file()
        or (os.name == "nt" and binary.suffix.lower() != ".exe")
        or (os.name != "nt" and not os.access(binary, os.X_OK))
    ):
        raise CaseError("ElmerSolver must be a native executable.")
    folder = new_run(c, root, "thermal")
    work = folder / "native"
    work.mkdir()
    write_elmer_input(c, work)
    report = {
        "schema_version": "1.0",
        "kind": "thermal_run",
        "request_sha256": case_digest(c),
        "application_version": __version__,
        "backend": "elmer",
        "backend_version": ELMER_VERSION,
        "status": "failed",
        "passed": False,
        "native_solver_executed": False,
        "native_solver_completed": False,
        "executable_sha256": native._hash(binary),
        "source_commit": ELMER_SOURCE_COMMIT,
        "tolerance_relative": 1e-6,
        "timeout_s": timeout_s,
    }
    try:
        native._execute(
            [str(binary), "--version"],
            work,
            min(timeout_s, 10),
            "version",
            solver_name="ElmerSolver",
        )
        if not re.search(
            r"Version:\s*26\.2(?:\D|$)", native._text(work / "version.stdout.log"), re.I
        ):
            raise SolveError("Thermal adapter requires ElmerSolver 26.2.")
        native._execute(
            [str(binary), "case.sif"],
            work,
            timeout_s,
            "solve",
            solver_name="ElmerSolver",
            on_start=lambda: report.update(native_solver_executed=True),
        )
        output = native._text(work / "solve.stdout.log") + native._text(
            work / "solve.stderr.log"
        )
        if re.search(
            r"\bFATAL\b|ERROR::|failed to converge|convergence not achieved",
            output,
            re.I,
        ):
            raise SolveError("Elmer reported fatal/nonconverged diagnostics.")
        if native._hash(binary) != report["executable_sha256"]:
            raise SolveError("Elmer executable changed during the run.")
        vtus = list(work.rglob("*.vtu"))
        if len(vtus) != 1:
            raise SolveError("Expected one serial steady-state VTU result.")
        report["native_solver_completed"] = True
        raw = read_thermal_vtu(vtus[0], c.mesh, mechanical=c.mechanical)
        result = validate_thermal_result(c, raw)
        (folder / "result.json").write_text(
            json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8"
        )
        report["checks"] = result["checks"]
        report["passed"] = all(
            math.isfinite(v) and v <= 1e-6 for v in result["checks"].values()
        )
        report["status"] = "verified" if report["passed"] else "physical_checks_failed"
        if not report["passed"]:
            raise SolveError("Elmer result failed thermal/structural physical checks.")
    except (OSError, ValueError, SolveError) as exc:
        report["error"] = str(exc)
        raise native.NativeCheckError(str(exc), folder) from exc
    finally:
        seal_run(folder, report)
    return folder
