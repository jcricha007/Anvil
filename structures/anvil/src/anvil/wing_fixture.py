"""Small synthetic installed wing, in mm. No aircraft or material qualification."""
from base64 import b64encode
from hashlib import sha256
from itertools import permutations, product
import json
from pathlib import Path
import re

import numpy as np

from .fitted_case import digest
from .fitted_mesh import orient


# X chordwise, Y outboard, Z up. Independent nodes on coincident boundaries.
BLOCKS = {
    "Skin": ((-4, 0, 2), (8, 14, 2)),
    "Spar": ((-1, 0, -2), (2, 12, 4)),
    "Rib": ((-4, 12, -2), (8, 2, 4)),
    "Root": ((-4, -2, -2), (8, 2, 6)),
}
CARD = dict(name="Synthetic alloy r1", E_GPa=70., nu=.3, density_kg_m3=2700.)
SITES = {"adhesive": ("Skin", [2.31, .87, 3.]), "seat": ("Spar", [0., .73, -.43])}


def _geometry(folder):
    import gmsh
    if gmsh.isInitialized():
        raise ValueError("Run the wing reference in a separate process with an idle Gmsh runtime.")
    gmsh.initialize([], readConfigFiles=False, interruptible=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        for name in [*BLOCKS, "structure"]:
            gmsh.clear()
            gmsh.model.add(name)
            for key, (corner, size) in BLOCKS.items():
                if name in (key, "structure"):
                    gmsh.model.occ.addBox(*corner, *size)
            gmsh.model.occ.synchronize()
            path = folder/("structure.step" if name == "structure" else f"part-{name}.step")
            gmsh.write(str(path))
            # Remove the writer timestamp and process-specific product counters.
            raw = path.read_bytes().replace(b"\r\n", b"\n")
            raw = re.sub(rb"FILE_NAME\(.*?\);",
                         b"FILE_NAME('reference.step','2000-01-01T00:00:00',('ANVIL'),('ANVIL'),'OCC','ANVIL','');",
                         raw, flags=re.S)
            labels = iter([name, *BLOCKS] if name == "structure" else [name])
            def label(match):
                tag = next(labels).encode()
                return b"PRODUCT('"+tag+b"','"+tag+b"'"
            raw = re.sub(rb"PRODUCT\('[^']*',\s*'[^']*'", label, raw)
            counter = iter(range(1, len(BLOCKS)+1))
            raw = re.sub(rb"(NEXT_ASSEMBLY_USAGE_OCCURRENCE\(')\d+'",
                         lambda m: m[1]+str(next(counter)).encode()+b"'", raw)
            if next(labels, None) is not None:
                raise ValueError("Unexpected STEP assembly layout.")
            path.write_bytes(raw)
    finally:
        gmsh.finalize()


def _grid(start, width, count):
    return start + (np.arange(count)+.5)*width/count


def kit(folder, *, sampling=4, width=8., seat_mm=0.):
    """Generate genuine STEP solids and a pinned HELIX installation schedule."""
    if sampling not in (2, 4, 8) or not 2 <= width <= 8 or not abs(seat_mm) <= .5:
        raise ValueError("Reference joint outside specimen.")
    folder = Path(folder)
    folder.mkdir()
    _geometry(folder)
    design = digest(BLOCKS)
    plan = dict(design_sha256=design, materials={key: CARD for key in BLOCKS}, joints={})
    record = dict(version=1, units="SI", design_sha256=design, parts=[], patches={}, schedules={})
    for key, (origin, size) in BLOCKS.items():
        data = (folder/f"part-{key}.step").read_bytes()
        # The installed mesher reserves 'spar' for cylindrical stock.
        record["parts"].append(dict(name=key, role="web" if key == "Spar" else key.lower(), parent="Wing",
            volume_mm3=int(np.prod(size)), centroid_mm=(np.array(origin)+np.array(size)/2).tolist(),
            sha256=sha256(data).hexdigest()))
    lines = ["id,a,b,contact_body,method,adhesive_mm,fasteners,hole_mm,area_mm2,kind,fitting"]

    def joint(a, b, sites, area, fastener=False):
        method = "Fastened" if fastener else "Bonded"
        key = a+"|"+b
        plan["joints"][key] = dict(method=method)
        record["patches"][key] = [[x/1000, y/1000, z/1000, area*1.e-6/len(sites)] for x, y, z in sites]
        lines.append(f"{key},{a},{b},{b},{method},0.1,{int(fastener)},{int(fastener)},{area},Reference,")

    joint("Skin", "Root", list(product(_grid(-width/2, width, sampling), [0.], _grid(2., 2., 2))), width*2)
    joint("Skin", "Spar", list(product([-.5, .5], _grid(0., 12., 6), [2.])), 24.)
    joint("Rib", "Skin", list(product(_grid(-4., 8., 4), [12.5, 13.5], [2.])), 16.)
    joint("Spar", "Root", [(0., 0., seat_mm)], 8., True)
    files = {"connections.csv": "\n".join(lines)+"\n", "bores.csv": "joint,index\n",
             "fasteners.csv": "joint,index,x_mm,y_mm,z_mm,nx,ny,nz,hole_mm,drilled\n"
                              f"Spar|Root,1,0,0,{seat_mm},0,1,0,1,False\n"}
    for name, text in files.items():
        (folder/name).write_bytes(text.encode())
        record["schedules"][name] = sha256(text.encode()).hexdigest()
    record["plan_sha256"] = digest(plan)
    payload = json.dumps(record, allow_nan=False).encode()
    (folder/"load-path.json").write_bytes(payload)
    packet = json.dumps(dict(version=1, bodies=list(BLOCKS), channels=[], studies=[],
                             installation_sha256=sha256(payload).hexdigest(),
                             design_sha256=design, plan_sha256=digest(plan))).encode()
    path = folder/"structure.step"
    raw = path.read_bytes()
    check = sha256(raw+packet).hexdigest().encode()
    header, rest = raw.split(b"\n", 1)
    step = header+b"\n/*HELIX-CONNECTIONS-1 "+check+b" "+b64encode(packet)+b"*/\n"+rest
    path.write_bytes(step)
    pin = sha256(step).hexdigest()
    manifest = dict(format="helix-structure", version=1, units="mm", design_sha256=design,
                    connections=dict(plan=plan), assembly=dict(sha256=pin))
    (folder/"structure.json").write_bytes(json.dumps(manifest).encode())
    return pin


def mesh(folder, parts, size, progress, *, wall_level=None):
    """Split each brick on its body diagonal with matching triangles on common faces."""
    level = round(2/size)
    if level not in (1, 2, 3) or size != 2/level:
        raise ValueError("Choose reference resolution 1, 2 or 3.")
    points, elements, bodies = [], [], []
    n = e = 0
    for part in parts:
        origin, dims = BLOCKS[part["name"]]
        axes = [np.linspace(o, o+d, int(d*level/2)+1) for o, d in zip(origin, dims)]
        if wall_level and part["name"] in ("Skin", "Spar"):
            i = 2 if part["name"] == "Skin" else 0
            axes[i] = np.linspace(origin[i], origin[i]+dims[i], wall_level+1)
        x = np.array(list(product(*axes)))
        shape = tuple(map(len, axes))
        strides = np.array([shape[1]*shape[2], shape[2], 1])
        base = np.indices(np.subtract(shape, 1)).reshape(3, -1).T@strides
        offsets = np.array([[0, a, a+b, a+b+c] for a, b, c in permutations(strides)])
        t = (base[:, None, None]+offsets).reshape(-1, 4).astype(np.int32)
        error = orient(x, t, part["volume_mm3"])
        points.append(.001*x)
        elements.append(t+n)
        bodies.append(dict(name=part["name"], role=part["role"], parent=part["parent"],
                           start=n, end=n+len(x), first=e, stop=e+len(t), volume_error=error, size_mm=size))
        n += len(x)
        e += len(t)
    return np.vstack(points), np.vstack(elements), bodies
