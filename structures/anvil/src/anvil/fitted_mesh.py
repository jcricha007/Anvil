"""Independent installed tetrahedra. Run Gmsh only in the isolated study worker."""
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components


def _cylinder(g, tag, size):
    """Mesh the two circular caps and axial stations of straight HELIX stock."""
    surfaces = g.model.getBoundary([(3, tag)], oriented=False)
    caps = [s for d, s in surfaces if g.model.getType(d, s) == "Plane"]
    occ = g.model.occ
    if len(caps) != 2 or len(surfaces) != 3 or not any(
            g.model.getType(d, t) == "Cylinder" for d, t in surfaces):
        raise ValueError("Stock needs one straight solid cylinder.")
    a, b = [np.array(occ.getCenterOfMass(2, k)) for k in caps]
    r = np.sqrt(occ.getMass(2, caps[0])/np.pi)
    length = np.linalg.norm(b-a)
    if not np.isclose(occ.getMass(3, tag), np.pi*r*r*length, rtol=1.e-6):
        raise ValueError("Cylinder and stock measurements disagree.")
    axis = (b-a)/length
    up = np.eye(3)[np.argmin(abs(axis))]
    tangent = np.cross(up, axis)
    tangent /= np.linalg.norm(tangent)
    count = max(20, int(np.ceil(2*np.pi*r/size)))
    steps = max(2, int(np.ceil(length/min(size, 3*r))))
    if (count+1)*(steps+1) > 50000:
        raise ValueError("Stock mesh exceeds the installed allowance.")
    theta = np.arange(count)*2*np.pi/count
    ring = (np.cos(theta)[:, None]*tangent + np.sin(theta)[:, None]*np.cross(axis, tangent))*r
    x = (np.linspace(a, b, steps+1)[:, None, :] + np.vstack(([0., 0., 0.], ring))).reshape(-1, 3)
    cells = []
    width = count+1
    for j in range(steps):
        lo = j*width
        for k in range(count):
            # Consistent side diagonal even at the seam.
            i, m = sorted((lo+1+k, lo+1+(k+1) % count))
            cells.extend(((lo, i, m, m+width), (lo, i, i+width, m+width),
                          (lo, lo+width, i+width, m+width)))
    return x, np.asarray(cells)


def regions(kit, spec):
    """Scope spherical fields to actual fitted parts, in installed millimetres."""
    result = {}
    if spec is None:
        return result
    allowed = {p["name"] for p in kit["parts"] if p["role"] not in ("pin", "spar")}

    def add(name, sites, radius, size, kind):
        if not name:
            return
        if name not in allowed or not np.isfinite(sites).all():
            raise ValueError(f"Invalid refinement member or position for {name}.")
        fields = result.setdefault(name, [])
        if len(fields)+len(sites) > 2048:
            raise ValueError(f"Too many local targets on {name}.")
        fields.extend((point, radius, size, kind) for point in sites)

    if spec.root_mm is not None:
        for joint in kit["contacts"]:
            if joint["kind"] != "Wing root":
                continue
            sites = np.asarray(kit["patches"][joint["id"]])[:, :3]*1000.
            for name in sorted({joint["a"], joint["contact_body"], joint.get("fitting", "")}):
                add(name, sites, spec.root_radius_mm, spec.root_mm, "root")
        if not result:
            raise ValueError("No installed wing-root contact patches to refine.")
    if spec.bore_mm is not None:
        if not kit["bores"]:
            raise ValueError("No drilled bore segments to refine.")
        for row in kit["bores"]:
            p, q = [np.array([float(row[prefix+k+"_mm"]) for k in "xyz"]) for prefix in ("", "end_")]
            count = int(np.ceil(np.linalg.norm(p-q)/spec.bore_radius_mm))+1
            if count > 2048:
                raise ValueError("Bore target spacing exceeds the local sampling budget.")
            add(row["part"], np.linspace(p, q, count), spec.bore_radius_mm, spec.bore_mm, "bore")
    return result


def _background(g, zones, size):
    field = g.model.mesh.field
    tags = []
    for (x, y, z), radius, target, _ in zones:
        if target >= size:
            continue
        tag = field.add("Ball")
        for key, value in dict(XCenter=x, YCenter=y, ZCenter=z, Radius=radius, VIn=target,
                               VOut=size, Thickness=min(2*radius, 1.5*(size-target))).items():
            field.setNumber(tag, key, float(value))
        tags.append(tag)
    if tags:
        selector = field.add("Min")
        field.setNumbers(selector, "FieldsList", tags)
        field.setAsBackgroundMesh(selector)


def _part(g, path, row, size, curvature, zones=()):
    g.clear()
    g.model.add("installed")
    g.model.occ.importShapes(str(path))
    g.model.occ.synchronize()
    bodies = g.model.getEntities(3)
    if len(bodies) != 1:
        raise ValueError("Require a single solid per part.")
    _, tag = bodies[0]
    # Gmsh's default OCC integration can displace a thin skin's centre by
    # millimetres. Use the same adaptive quadrature as the HELIX manifest.
    from OCP.BRep import BRep_Builder
    from OCP.BRepGProp import BRepGProp
    from OCP.BRepTools import BRepTools
    from OCP.GProp import GProp_GProps
    from OCP.TopoDS import TopoDS_Shape
    shape, props = TopoDS_Shape(), GProp_GProps()
    with TemporaryDirectory() as tmp:
        source = Path(tmp)/"member.brep"
        g.write(str(source))
        if not BRepTools.Read_s(shape, str(source), BRep_Builder()):
            raise ValueError("Cannot verify the installed solid.")
    error = BRepGProp.VolumeProperties_s(shape, props, 1.e-9, True)
    if (not 0 <= error <= 1.e-7 or not np.isclose(props.Mass(), row["volume_mm3"], rtol=1.e-4)
            or np.linalg.norm(np.subtract(props.CentreOfMass().Coord(), row["centroid_mm"])) > .05):
        raise ValueError("STEP mass properties do not match the installed part.")
    if row["role"] in {"pin", "spar"}:
        return _cylinder(g, tag, size)
    for key, value in dict(MeshSizeMin=min([.25, size/10]+[z[2] for z in zones]), MeshSizeMax=size,
            MeshSizeFromCurvature=curvature, MeshSizeExtendFromBoundary=0,
            Algorithm3D=1, Algorithm=6, MinimumCirclePoints=10).items():
        g.option.setNumber("Mesh."+key, value)
    _background(g, zones, size)
    g.model.mesh.generate(3)
    labels, points, _ = g.model.mesh.getNodes()
    kinds, _, elements = g.model.mesh.getElements(3)
    if list(kinds) != [4] or not len(labels):
        raise ValueError("A first-order tetrahedral mesh is required.")
    order = np.argsort(labels)
    return points.reshape(-1, 3)[order], np.searchsorted(labels[order], elements[0].reshape(-1, 4))


def orient(x, t, expected):
    if not (np.isfinite(x).all() and len(t) and t.min() >= 0 and t.max() < len(x)):
        raise ValueError("Invalid tetrahedra.")
    det = np.linalg.det(x[t[:, 1:]]-x[t[:, :1]])
    neg = det < 0
    t[neg] = t[neg][:, [0, 2, 1, 3]]
    v = np.abs(det)/6
    error = abs(v.sum()/expected-1.)
    if not (v.min() > 1.e-12 and error < .03):
        raise ValueError(f"Degenerate mesh or volume error {error:.2%}. Refine this part.")
    ix = t[:, 1:].ravel()
    iy = np.repeat(t[:, 0], 3)
    edges = coo_matrix((np.ones(len(ix)), (ix, iy)), shape=(len(x), len(x)))
    if connected_components(edges, directed=False, return_labels=False) != 1:
        raise ValueError("Disconnected mesh or unused node.")
    return float(error)


def generate(folder, parts, size, progress=print, *, local=None, probe=None):
    if version("gmsh") != "4.15.2":
        raise ValueError("The fitted assembly worker requires Gmsh 4.15.2.")
    import gmsh as g
    if probe is not None and not any(p["name"] == probe.part and p["role"] == "skin" for p in parts):
        raise ValueError("Select a skin present in the HELIX kit.")
    points, cells, bodies = [], [], []
    n = e = 0

    def start():
        g.initialize([], readConfigFiles=False, interruptible=False)
        g.option.setNumber("General.Terminal", 0)
        g.option.setNumber("General.NumThreads", 1)
        g.option.setString("Geometry.OCCTargetUnit", "MM")

    start()
    try:
        for row in parts:
            name = row["name"]
            progress(f"Meshing {name}")
            issues = []
            for h, curvature in ((size, 12), (size*.75, 16), (size*.55, 18)):
                try:
                    zones = tuple((local or {}).get(name, ()))
                    path = folder/f"part-{name}.step"
                    x, t = _part(g, path, row, h, curvature, zones)
                    if probe is not None and probe.part == name:
                        from .fitted_skin import refine

                        def rebuild(field):
                            return _part(g, path, row, h, curvature, zones+(field,))

                        x, t = refine(x, t, probe, rebuild, h, progress)
                    error = orient(x, t, row["volume_mm3"])
                    break
                except Exception as exc:
                    issues.append(str(exc))
                    g.finalize()
                    start()
            else:
                raise ValueError(f"{name} could not be meshed. "+" / ".join(issues))
            if n+len(x) > 260000 or e+len(t) > 800000:
                raise ValueError("Assembly exceeds 260,000 nodes or 800,000 cells. Increase the size.")
            points.append(x*.001)
            cells.append(t+n)
            bodies.append(dict(name=name, role=row["role"], parent=row["parent"], start=n, end=n+len(x),
                               first=e, stop=e+len(t), volume_error=error, size_mm=h, curvature=curvature))
            n += len(x)
            e += len(t)
    finally:
        g.finalize()
    return np.concatenate(points), np.concatenate(cells).astype(np.int32), bodies
