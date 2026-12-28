"""Explicit solid wing-panel idealization with disjoint, conforming joints."""
from itertools import permutations

import numpy as np
from pydantic import Field, FiniteFloat, StrictInt, model_validator

from .assemblies import AssemblyBody, BondedAssemblyCase, BondedInterface
from .models import Material, Record
from .solids import EDGES, FACES, SolidMesh, SolidSupport

Vector = tuple[FiniteFloat, FiniteFloat, FiniteFloat]


class WingPanel(Record):
    """Span axis follows the spar. The root fitting joins only the web end."""
    root_m: Vector = (0, 0, 0)
    tip_m: Vector = (0, .4, 0)
    up: Vector = (0, 0, 1)
    chord_m: FiniteFloat = Field(default=.16, gt=0)
    tip_chord_m: FiniteFloat = Field(default=.12, gt=0)
    clear_height_m: FiniteFloat = Field(default=.04, gt=0)
    skin_m: FiniteFloat = Field(default=.003, gt=0)
    web_m: FiniteFloat = Field(default=.008, gt=0)
    fitting_length_m: FiniteFloat = Field(default=.025, gt=0)
    spar_name: str = "main_spar"
    datum_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    spans: StrictInt = Field(default=8, ge=2, le=32)
    half_chord_cells: StrictInt = Field(default=2, ge=1, le=6)
    thickness_cells: StrictInt = Field(default=1, ge=1, le=3)

    @model_validator(mode="after")
    def dimensions(self):
        span = np.subtract(self.tip_m, self.root_m)
        if (np.linalg.norm(span) < 1e-5 or np.linalg.norm(self.up) < 1e-10
                or np.linalg.norm(np.cross(span, self.up)) < 1e-5*np.linalg.norm(span)*np.linalg.norm(self.up)):
            raise ValueError("Specify a finite spar axis and independent up direction.")
        if self.web_m >= min(self.chord_m, self.tip_chord_m):
            raise ValueError("Web thickness must be less than both chords.")
        if self.skin_m >= self.clear_height_m/2:
            raise ValueError("Skin thickness must be less than half the web height.")
        return self


class WebRib(Record):
    """One transverse stiffener station, clipped short of both skin joints."""
    fraction: FiniteFloat = Field(gt=0, lt=1)
    width_m: FiniteFloat = Field(gt=0)


def panel_assembly(recipe, *, rib=None):
    """Split every brick along the same diagonal and reuse quadratic edge nodes."""
    r = WingPanel.model_validate(recipe)
    axis = np.subtract(r.tip_m, r.root_m)
    span = np.linalg.norm(axis)
    y = axis/span
    x = np.cross(y, r.up)
    x /= np.linalg.norm(x)
    basis = np.column_stack((x, y, np.cross(x, y)))
    n = r.half_chord_cells
    # Integer grid IDs, never a proximity or contact tolerance. At the root
    # the transverse fitting meets the middle half of the web's end only.
    half = r.clear_height_m/2
    z = np.r_[np.linspace(-half-r.skin_m, -half, r.thickness_cells+1)[:-1],
              np.linspace(-half, half, 5),
              np.linspace(half, half+r.skin_m, r.thickness_cells+1)[1:]]
    points, grid, mids, elements = [], {}, {}, []
    names = ["upper_skin", "lower_skin", r.spar_name, "root_fitting"]
    stations = [j/r.spans for j in range(r.spans+1)]
    pairs = [("upper_web", 0, 2), ("lower_web", 1, 2), ("web_root", 2, 3)]
    if rib is not None:
        rib = WebRib.model_validate(rib)
        a, b = rib.fraction-rib.width_m/(2*span), rib.fraction+rib.width_m/(2*span)
        if not 0 < a < b < 1:
            raise ValueError("The rib must fit between the fitting and the tip.")
        # One conforming cell across the rib, with separate inboard and
        # outboard subdivisions. Avoid a sliver beside a pre-existing station.
        rib_index = min(r.spans-1, max(1, round(r.spans*rib.fraction)))
        stations = [*np.linspace(0., a, rib_index+1), *np.linspace(b, 1., r.spans-rib_index+1)]
        names += ["fore_rib", "aft_rib"]
        pairs += [("fore_web", 4, 2), ("aft_web", 5, 2)]
    groups = [[] for _ in names]
    if len(set(names)) != len(names):
        raise ValueError("The spar must have its own component name.")

    def corner(i, j, k):
        if (i, j, k) not in grid:
            s = stations[max(j, 0)]
            chord = (1-s)*r.chord_m + s*r.tip_chord_m
            x0 = r.web_m/2
            u = (-x0-(n-i)*(chord/2-x0)/n if i <= n else
                 x0+(i-n-1)*(chord/2-x0)/n)
            v = s*span if j >= 0 else -r.fitting_length_m
            grid[i, j, k] = len(points)
            points.append(basis @ [u, v, z[k]] + r.root_m)
        return grid[i, j, k]

    def brick(i, j, k, body):
        for perm in permutations(range(3)):
            pos = [i, j, k]
            row = [corner(*pos)]
            for direction in perm:
                pos[direction] += 1
                row.append(corner(*pos))
            xyz = np.asarray([points[p] for p in row])
            if np.linalg.det(xyz[1:]-xyz[0]) < 0:
                row[1], row[2] = row[2], row[1]
            for a, b in EDGES:
                key = tuple(sorted((row[a], row[b])))
                if key not in mids:
                    mids[key] = len(points)
                    points.append((points[key[0]]+points[key[1]])/2)
                row.append(mids[key])
            groups[body].append(len(elements))
            elements.append(row)

    t = r.thickness_cells
    for j in range(len(stations)-1):
        for i in range(2*n+1):
            for k in range(t):
                brick(i, j, t+4+k, 0)
                brick(i, j, k, 1)
            if rib is not None and j == rib_index and i != n:
                fore = (i < n) == (x[0] > 0)
                for k in (t+1, t+2):
                    brick(i, j, k, 4 if fore else 5)
        for k in range(t, t+4):
            brick(n, j, k, 2)
    for i in range(2*n+1):
        for k in (t+1, t+2):
            brick(i, -1, k, 3)

    regions = {}
    for name, grid_ids, body in (
            ("upper_wall", {v for (_, _, k), v in grid.items() if k == len(z)-1}, 0),
            ("lower_wall", {v for (_, _, k), v in grid.items() if k == 0}, 1),
            ("fitting_mount", {v for (_, j, _), v in grid.items() if j == -1}, 3)):
        regions[name] = [(e, f) for e in groups[body] for f, face in enumerate(FACES, 1)
                         if all(elements[e][q] in grid_ids for q in face[:3])]
    mesh = SolidMesh(nodes=np.asarray(points).tolist(), tetrahedra=elements, face_regions=regions,
                     provenance=dict(wing_panel=r.model_dump(mode="json"),
                                     **({"web_rib": rib.model_dump(mode="json")} if rib else {})))
    material = Material(name="Example isotropic material", young_modulus_pa=70e9, poisson_ratio=.3)
    return BondedAssemblyCase(name="Wing panel and internal root fitting", mesh=mesh,
        bodies=[AssemblyBody(name=name, elements=ids, material=material)
                for name, ids in zip(names, groups)],
        bonds=[BondedInterface(name=name, body_a=names[a], body_b=names[b])
               for name, a, b in pairs],
        supports=[SolidSupport(node=i) for i in mesh.region_nodes("fitting_mount")])
