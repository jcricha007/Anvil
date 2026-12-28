"""Static load authoring and read-only summaries of retained WHISPER evidence."""
from pathlib import Path

import numpy as np

from .solids import SolidCase, SolidForce, shape


def mass_weights(mesh, density):
    """Integrate rho*N_i*det(J) for C3D10, including curved mid-side geometry.

    Tensor Gauss quadrature on a Duffy-transformed cube is exact through
    degree five on the tetrahedron. Negative corner weights are expected.
    """
    if not np.isfinite(density) or density <= 0:
        raise ValueError("Enter a positive mass density in kg/m³.")
    points, weights = np.polynomial.legendre.leggauss(4)
    rule = list(zip((points + 1) / 2, weights / 2))
    nodes = np.asarray(mesh.nodes, float)
    cells = np.asarray(mesh.tetrahedra, int)
    result = np.zeros(len(nodes))
    terms = []
    for u, wu in rule:
        for v, wv in rule:
            for t, wt in rule:
                r = (1-u)*(1-v)
                n, d = shape([u, (1-u)*v, r*t, r*(1-t)])
                terms.append((n*wu*wv*wt*(1-u)*r, d))
    # For affine elements the determinant is constant and the exact
    # normalized integrals are -1/20 at corners and 1/5 at edge nodes.
    from .solids import EDGES
    for start in range(0, len(cells), 2048):
        block = cells[start:start+2048]
        xyz = nodes[block]
        mid = np.stack([(xyz[:, i]+xyz[:, j])/2 for i, j in EDGES], axis=1)
        if np.allclose(mid, xyz[:, 4:], rtol=0, atol=1e-13):
            det = np.linalg.det(xyz[:, 1:4]-xyz[:, :1])
            if np.any(det <= 0):
                raise ValueError("Invalid element volume.")
            local = det[:, None] * np.array([-0.05]*4 + [0.2]*6) / 6
        else:
            local = np.zeros(block.shape)
            for n, d in terms:
                det = np.linalg.det(xyz.transpose(0, 2, 1) @ d)
                if np.any(det <= 0):
                    raise ValueError("A curved element has a nonpositive Jacobian.")
                local += det[:, None]*n
        np.add.at(result, block, density*local)
    if not np.isfinite(result).all() or result.sum() <= 0:
        raise ValueError("Invalid integrated mass.")
    return result


def add_static_loading(case, kind, vector, *, density=None, node=None):
    """Produce an ordinary replayable solid case, preserving other forces."""
    v = np.asarray(vector, float)
    if v.shape != (3,) or not np.isfinite(v).all() or not np.any(v):
        raise ValueError("Enter a finite, nonzero XYZ vector.")
    forces = np.zeros((len(case.mesh.nodes), 3))
    for f in case.forces:
        forces[f.node] += f.force_n
    if kind == "Point force":
        if type(node) is not int or not 0 <= node < len(forces):
            raise ValueError("Pick a node on the active mesh or enter its zero-based index.")
        forces[node] += v
        net = v
    elif kind in ("Gravity", "Frame acceleration"):
        mass = mass_weights(case.mesh, float(density))
        acceleration = v if kind == "Gravity" else -v
        forces += mass[:, None]*acceleration
        net = mass.sum()*acceleration
    else:
        raise ValueError("Unknown static load.")
    data = case.model_dump(mode="json")
    data["forces"] = [SolidForce(node=i, force_n=tuple(row)) for i, row in enumerate(forces) if row.any()]
    return SolidCase.model_validate(data), net


def source_summary(directory):
    """Inspect the original retained case. Never infer altitude from pressure."""
    from whisper.captured_project_setup import _read, _no_link_path
    from whisper.models import RunManifest, ConvergenceCriteria
    from whisper.pressure_exchange import inspect_pressure
    from whisper.su2_results import assess_su2_run
    from whisper.capsule_pressure import source_context

    root = Path(directory)
    _no_link_path(root)
    packet = None
    if (root / "pressure.json").is_file():
        packet = inspect_pressure(root)
        root = root / "source"
    if (root / "whisper-evidence.json").is_file():
        if packet:
            return "Slipstream modelSurface\nVerified pressure bundle. Numerical checks passed."
        return "Slipstream evidence. Preview to verify alignment and numerical checks."
    capsule = (root / "receipt.json").is_file() and (root / "admission.json").is_file()
    if capsule and (root / "execution.json").exists():
        raise ValueError("Ambiguous run format.")
    if capsule:
        context = source_context(root, ConvergenceCriteria())
        cfg = context["config"]
        mach, alpha = float(cfg["MACH_NUMBER"]), float(cfg["AOA"])
        altitude = None
        failures = context["failed"]
    elif (root / "execution.json").is_file():
        manifest = RunManifest.model_validate_json(_read(root/"manifest.json", 2*1024**2))
        flow = manifest.case.flow
        mach, alpha = flow.mach, flow.angle_of_attack_deg
        altitude = manifest.case.atmosphere.altitude_m
        failures = [] if packet else [gate.name for gate in assess_su2_run(
            root, ConvergenceCriteria()).quality_gates if not gate.passed]
    else:
        raise ValueError("Choose a retained WHISPER run, capsule or verified pressure bundle.")
    def fmt(value, suffix=""):
        return f"{value:g}{suffix}" if value is not None and np.isfinite(value) else "Unavailable"
    state = ("Verified pressure bundle (initial convergence allowed)" if packet and packet.get("allow_initially_converged") else
             "Verified pressure bundle. Convergence checks passed." if packet else
             "Checks failed · " + ", ".join(failures) if failures else "Convergence checks passed")
    return (f"Mach {fmt(mach)}    ·    α {fmt(alpha, '°')}    ·    Altitude {fmt(altitude, ' m')}"
            f"\n{state}")
