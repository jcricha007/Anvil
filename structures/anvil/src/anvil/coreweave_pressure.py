"""Conservative load projection onto a flat Kirchhoff plate, in SI units."""
from pathlib import Path
from hashlib import sha256
import numpy as np

from .cfd_transfer import pressure_forces
from .coreweave_mapping import coverage, _pairs, intersection
from .coreweave_panel import Panel, grid, frame
from .coreweave_review import digest


def capture(folder):
    """Derive the packet from retained CFD evidence before accepting a source."""
    from whisper.pressure_exchange import inspect_pressure
    return inspect_pressure(Path(folder))


def inventory(folder):
    """Byte identities are distinct from the reconstructed pressure field."""
    root = Path(folder).resolve(strict=True)
    files = {}
    total = 0
    for i, path in enumerate(root.rglob("*")):
        if i >= 520 or path.is_symlink() or path.resolve() != path:
            raise ValueError("Unexpected pressure inventory.")
        if path.is_file():
            total += path.stat().st_size
            if total > 576*1024**2:
                raise ValueError("Pressure bundle exceeds review budget.")
            h = sha256()
            with path.open("rb") as stream:
                for block in iter(lambda: stream.read(1024**2), b""):
                    h.update(block)
            files[path.relative_to(root).as_posix()] = h.hexdigest()
    return files


def retained(folder):
    before = inventory(folder)
    packet = capture(folder)
    if before != inventory(folder):
        raise ValueError("Source changed during capture.")
    return packet, before


def recheck(setup, folder=None):
    if folder is None or not setup.get("pressure_inventory"):
        return "unknown"
    packet, files = retained(folder)
    return ("match" if files == setup["pressure_inventory"] and
            digest(packet) == setup["pressure_sha256"] else "different")


def bind(setup, packet):
    """Freeze a pressure-only request without a dependency on a live folder."""
    Panel.model_validate(setup)
    return dict(setup, version="coreweave-pressure-1", pressure=packet,
                pressure_sha256=digest(packet))


def preview(raw, request, folder, expected=None):
    from .coreweave_panel import constitutive
    setup = request["setup"]
    packet, files = retained(folder)
    token = digest([packet, files]) if files else digest(packet)
    if expected is not None and token != expected:
        raise ValueError("Pressure changed since preview.")
    constitutive(raw, Panel.model_validate(setup))
    _, audit = transfer(setup, packet)
    bound = bind(setup, packet)
    if files:
        bound["pressure_inventory"] = files
    return dict(request, setup=bound), dict(audit, source=token)


def solve(raw, setup, case, policy=None):
    from .coreweave_flat import solve as flat
    base = dict(setup)
    packet = base.pop("pressure")
    files = base.pop("pressure_inventory", {})
    if base.pop("pressure_sha256") != digest(packet):
        raise ValueError("Retained pressure changed.")
    base["version"] = "coreweave-flat-1"
    forces, audit = transfer(base, packet)
    if files:
        audit["source"] = digest([packet, files])
    result = flat(raw, base, case, policy, distributed=(forces, audit))
    result["transfer"] = audit
    return result


def _rule():
    # A bicubic basis times linear pressure has degree seven. A Duffy
    # transform introduces one more degree from its Jacobian.
    t, w = np.polynomial.legendre.leggauss(5)
    a, b = np.meshgrid((1+t)/2, (1+t)/2)
    return a.ravel(), ((1-a)*b).ravel(), (np.outer(w, w)*(1-a)/4).ravel()


def _shape(t, h):
    return np.array([1-3*t*t+2*t**3, h*t*(1-t)**2, 3*t*t-2*t**3, h*t*t*(t-1)])


def transfer(setup, packet):
    """Map only an unloaded, coincident, right-handed rectangular surface."""
    p = Panel.model_validate(setup)
    if p.extension_m is not None or any(p.tip_force_n) or p.tip_moment_nm:
        raise ValueError("Pressure requires a panel without other loads.")
    if (packet.get("format") != "whisper-pressure-surface" or packet.get("schema_version") != 1
            or packet.get("units") != "SI" or packet.get("normal_convention") != "solid_outward"):
        raise ValueError("Expected outward WHISPER SI pressure.")
    ref = packet["reference_pressure_pa"]
    absolute = np.asarray(packet["absolute_pressure_pa"], float)
    if type(ref) not in (int, float) or not np.isfinite(ref) or ref < 0 or np.any(absolute <= 0):
        raise ValueError("Invalid reference or absolute pressure.")
    fluid = pressure_forces(packet)
    basis = frame(p.axis_x, p.axis_y)
    xyz = (np.asarray(packet["points_m"])-p.origin_m) @ basis
    if np.max(abs(xyz[:, 2])) > 1e-8:
        raise ValueError("Offset or non-coplanar pressure surface.")
    indices = np.asarray(packet["triangles"])
    triangles = xyz[indices, :2]
    _, cells, xy = grid(p)
    quads = xy[cells]
    area = coverage(triangles, quads)
    h, k = p.length_m/p.nx, p.width_m/p.ny
    a, b, weights = _rule()
    loads = np.zeros((len(xy), 6))
    q = absolute-ref
    for i, j, overlap in _pairs(triangles, quads):
        if overlap <= 0:
            continue
        tri = triangles[i]
        values = q[indices[i]]
        gradient = np.linalg.solve(tri[1:]-tri[0], values[1:]-values[0])
        poly = intersection(tri, quads[j])
        for m in range(1, len(poly)-1):
            u, v = poly[m]-poly[0], poly[m+1]-poly[0]
            points = poly[0] + a[:, None]*u + b[:, None]*v
            pressure = values[0]+(points-tri[0])@gradient
            forces = -weights*abs(u[0]*v[1]-u[1]*v[0])*pressure
            x, y = (points-quads[j, 0]).T
            block = (_shape(x/h, h)*forces) @ _shape(y/k, k).T
            for node, (s, t) in zip(cells[j], ((0,0),(2,0),(2,2),(0,2))):
                loads[node, 2:] += block[s:s+2, t:t+2].T.ravel()
    origin = np.array([0, p.width_m/2, 0])
    source = fluid @ basis
    total = source.sum(axis=0)
    torque = np.cross(xyz-origin, source).sum(axis=0)
    arm = np.column_stack([xy, np.zeros(len(xy))])-origin
    mapped = loads[:, :3].sum(axis=0)
    moment = np.cross(arm, loads[:, :3]).sum(axis=0)
    moment += [loads[:, 4].sum(), -loads[:, 3].sum(), 0]
    scale = area*float(max(abs(q)))
    if not scale or not np.isfinite(loads).all():
        raise ValueError("Empty or invalid gauge loads.")
    errors = [np.linalg.norm(total-mapped)/scale,
              np.linalg.norm(torque-moment)/(scale*max(p.width_m, p.length_m))]
    if not all(e < 1e-8 for e in errors):
        raise ValueError("Pressure transfer failed force or moment balance.")
    audit = dict(source=digest(packet), area_m2=area, frame="local, clamped edge midpoint",
                 gauge_range_pa=[float(q.min()), float(q.max())], force_n=mapped.tolist(),
                 moment_nm=moment.tolist(), source_force_n=total.tolist(),
                 source_moment_nm=torque.tolist(), relative_errors=list(map(float, errors)))
    return loads, audit
