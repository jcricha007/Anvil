"""SI contracts for orientable, conforming planar S8 skin/rib/spar panels."""
from typing import Literal
import numpy as np
from pydantic import Field, FiniteFloat, StrictInt, model_validator
from .models import Record, Material

EDGE_NODES = ((0, 1, 4), (1, 2, 5), (2, 3, 6), (3, 0, 7))
G, W = np.polynomial.legendre.leggauss(3)
SHELL_DRAFT_DEFAULTS = dict(name='Skin panel', role='skin', length='.5', width='.1', thickness='.002',
    nx='8', ny='2', E='7e10', nu='.3', pressure='0', tip='0,0,-.1', origin='0,0,0', axis_x='1,0,0', axis_y='0,1,0')


def validate_shell_document(value):
    """Bounded host draft, preserving incomplete text without asserting validity."""
    if (not isinstance(value,dict) or set(value)!={'format','version','fields'}
            or value['format']!='anvil-shell-draft' or type(value['version']) is not int or value['version']!=1
            or not isinstance(value['fields'],dict) or set(value['fields'])!=set(SHELL_DRAFT_DEFAULTS)
            or any(not isinstance(v,str) or len(v)>1024 or '\x00' in v for v in value['fields'].values())):
        raise ValueError('Unsupported shell tool draft.')
    return dict(format='anvil-shell-draft',version=1,fields=dict(value['fields']))


def case_from_shell_document(value):
    fields=validate_shell_document(value)['fields']
    vector=lambda key:tuple(float(v.strip()) for v in fields[key].split(','))
    return panel_case(name=fields['name'],role=fields['role'],length_m=float(fields['length']),
        width_m=float(fields['width']),thickness_m=float(fields['thickness']),nx=int(fields['nx']),ny=int(fields['ny']),
        material=Material(young_modulus_pa=float(fields['E']),poisson_ratio=float(fields['nu'])),
        pressure_pa=float(fields['pressure']),tip_force_n=vector('tip'),origin=vector('origin'),
        axis_x=vector('axis_x'),axis_y=vector('axis_y'))


def shape8(x, y):
    """Serendipity quadrilateral shape functions and natural derivatives."""
    n = []; dx = []; dy = []
    for a, b in ((-1,-1), (1,-1), (1,1), (-1,1)):
        n.append((1+a*x)*(1+b*y)*(a*x+b*y-1)/4)
        dx.append(a*(1+b*y)*(2*a*x+b*y)/4)
        dy.append(b*(1+a*x)*(a*x+2*b*y)/4)
    n.extend(((1-x*x)*(1-y)/2, (1+x)*(1-y*y)/2,
              (1-x*x)*(1+y)/2, (1-x)*(1-y*y)/2))
    dx.extend((-x*(1-y), (1-y*y)/2, -x*(1+y), -(1-y*y)/2))
    dy.extend((-(1-x*x)/2, -(1+x)*y, (1-x*x)/2, -(1-x)*y))
    return np.array(n), np.column_stack((dx, dy))


class ShellForce(Record):
    node: StrictInt = Field(ge=0)
    force_n: tuple[FiniteFloat, FiniteFloat, FiniteFloat]


class ShellCase(Record):
    schema_version: Literal['1.0'] = '1.0'
    kind: Literal['shell_panel'] = 'shell_panel'
    units: Literal['SI'] = 'SI'
    name: str = Field(default='Shell panel', min_length=1, max_length=120)
    role: Literal['panel', 'skin', 'rib', 'spar'] = 'panel'
    nodes: list[tuple[FiniteFloat, FiniteFloat, FiniteFloat]] = Field(min_length=8, max_length=20000)
    quads: list[tuple[StrictInt, StrictInt, StrictInt, StrictInt, StrictInt, StrictInt, StrictInt, StrictInt]] = Field(min_length=1, max_length=5000)
    material: Material
    thickness_m: FiniteFloat = Field(gt=0)
    clamped_nodes: list[StrictInt] = Field(min_length=2)
    forces: list[ShellForce] = Field(default_factory=list)
    # Positive pressure acts opposite the normal from the ordered corners.
    pressure_pa: FiniteFloat = 0.

    @model_validator(mode='after')
    def mesh_contract(self):
        points = np.asarray(self.nodes)
        count = len(points)
        span = float(np.ptp(points, axis=0).max())
        if not np.isfinite(span) or span <= 0 or not 1e-6 <= self.thickness_m/span <= .1:
            raise ValueError('Shell thickness/span must be between 1e-6 and 0.1.')
        if len(set(self.nodes)) != count:
            raise ValueError('Shell nodes must be unique.')
        if len(set(self.clamped_nodes)) != len(self.clamped_nodes) or any(i < 0 or i >= count for i in self.clamped_nodes):
            raise ValueError('Clamp nodes must be unique valid node IDs.')
        if any(f.node >= count for f in self.forces):
            raise ValueError('Unknown shell force node.')
        used, roles, edges = set(), {}, {}
        normal = None
        for e, row in enumerate(self.quads):
            if len(set(row)) != 8 or min(row) < 0 or max(row) >= count:
                raise ValueError('Invalid S8 connectivity.')
            used.update(row)
            xyz = points[list(row)]
            candidate = np.cross(xyz[1]-xyz[0], xyz[3]-xyz[0])
            area = np.linalg.norm(candidate)
            if not np.isfinite(area) or area <= span*span*1e-14:
                raise ValueError('Degenerate shell face.')
            candidate /= area
            if normal is None: normal = candidate
            if np.dot(candidate, normal) < 1-1e-10:
                raise ValueError('Shell faces must have consistent normals in a single plane.')
            for i, node in enumerate(row):
                role = i < 4
                if node in roles and roles[node] != role:
                    raise ValueError('A corner cannot also be a midside node.')
                roles[node] = role
            for a, b, m in EDGE_NODES:
                if np.linalg.norm(xyz[m]-(xyz[a]+xyz[b])/2) > span*1e-10:
                    raise ValueError('Shell midside nodes must lie at straight-edge midpoints.')
                key = tuple(sorted((row[a], row[b])))
                edges.setdefault(key, []).append((e, row[a], row[b], row[m]))
            for x in (*G,-1.,1.):
                for y in (*G,-1.,1.):
                    _, derivative = shape8(x, y)
                    tangent = xyz.T@derivative
                    if np.dot(np.cross(tangent[:,0], tangent[:,1]), normal) <= span*span*1e-14:
                        raise ValueError('Shell Jacobian must remain positive.')
        if used != set(range(count)):
            raise ValueError('Shell mesh contains unused nodes.')
        if np.max(np.abs((points-points[0])@normal)) > span*1e-10:
            raise ValueError('This shell adapter accepts planar panels; curved/joined skins require separate qualification.')
        adjacency = {i:set() for i in range(len(self.quads))}
        for pairs in edges.values():
            if len(pairs) > 2:
                raise ValueError('Nonmanifold shell edge.')
            if len(pairs) == 2:
                a, b = pairs
                if a[1:] != (b[2], b[1], b[3]):
                    raise ValueError('Shared shell edges must match orientation and midside nodes.')
                adjacency[a[0]].add(b[0]); adjacency[b[0]].add(a[0])
        seen, todo = set(), [0]
        while todo:
            e = todo.pop()
            if e in seen: continue
            seen.add(e); todo.extend(adjacency[e]-seen)
        if len(seen) != len(self.quads):
            raise ValueError('The shell panel must be connected through shared edges.')
        # Convex planar cells must not overlap away from their shared boundary.
        # Sweep their bounding boxes, then use the separating-axis theorem.
        direction=points[self.quads[0][1]]-points[self.quads[0][0]]; direction/=np.linalg.norm(direction)
        basis=np.column_stack((direction,np.cross(normal,direction)))
        polygons=(points[np.asarray(self.quads)[:,:4]]-points[0])@basis
        lower,upper=polygons.min(axis=1),polygons.max(axis=1)
        active=[]; tolerance=span*1e-10
        for index in np.argsort(lower[:,0]):
            active=[other for other in active if upper[other,0]>lower[index,0]+tolerance]
            for other in active:
                if upper[other,1]<=lower[index,1]+tolerance or upper[index,1]<=lower[other,1]+tolerance:
                    continue
                a,b=polygons[index],polygons[other]
                edges2=np.vstack((np.roll(a,-1,axis=0)-a,np.roll(b,-1,axis=0)-b))
                axes=np.column_stack((-edges2[:,1],edges2[:,0])); axes/=np.linalg.norm(axes,axis=1)[:,None]
                pa,pb=a@axes.T,b@axes.T
                overlap=np.minimum(pa.max(axis=0),pb.max(axis=0))-np.maximum(pa.min(axis=0),pb.min(axis=0))
                if np.all(overlap>tolerance): raise ValueError('Shell panel elements overlap.')
            active.append(index)
        return self


def panel_case(*, length_m=.5, width_m=.1, thickness_m=.002, nx=8, ny=2,
               material=None, origin=(0.,0.,0.), axis_x=(1.,0.,0.), axis_y=(0.,1.,0.),
               pressure_pa=0., tip_force_n=(0.,0.,-.1), name='Shell panel', role='panel'):
    """Author a rectangular skin, rib or spar panel in any Cartesian orientation."""
    if type(nx) is not int or type(ny) is not int or not 1 <= nx <= 100 or not 1 <= ny <= 100:
        raise ValueError('Choose 1 to 100 elements along each panel direction.')
    dims = np.array([length_m, width_m, thickness_m], float)
    x, y, p = np.array(axis_x, float), np.array(axis_y, float), np.array(origin, float)
    if (not np.isfinite(dims).all() or np.any(dims <= 0) or p.shape != (3,) or x.shape != (3,) or y.shape != (3,)
            or not np.isfinite(np.r_[p,x,y]).all() or np.linalg.norm(x) == 0 or np.linalg.norm(y) == 0):
        raise ValueError('Panel dimensions and orientation must be finite and nondegenerate.')
    x /= np.linalg.norm(x); y /= np.linalg.norm(y)
    if abs(np.dot(x,y)) > 1e-10:
        raise ValueError('Panel length and width axes must be orthogonal.')
    nodes, lookup = [], {}
    for j in range(2*ny+1):
        for i in range(2*nx+1):
            if i%2 and j%2: continue
            lookup[i,j] = len(nodes)
            nodes.append(tuple(p+x*length_m*i/(2*nx)+y*width_m*j/(2*ny)))
    quads = [tuple(lookup[2*i+a,2*j+b] for a,b in ((0,0),(2,0),(2,2),(0,2),(1,0),(2,1),(1,2),(0,1)))
             for j in range(ny) for i in range(nx)]
    forces = np.zeros((len(nodes),3))
    tip = np.asarray(tip_force_n, float)
    if tip.shape != (3,) or not np.isfinite(tip).all(): raise ValueError('Tip force must be a finite 3-vector.')
    for j in range(ny):
        for offset, weight in ((0,1/6),(1,4/6),(2,1/6)):
            forces[lookup[2*nx,2*j+offset]] += tip*weight/ny
    return ShellCase(name=name, role=role, nodes=nodes, quads=quads, thickness_m=thickness_m,
        material=material or Material(young_modulus_pa=70e9, poisson_ratio=.3),
        clamped_nodes=[node for (i,j),node in lookup.items() if i == 0], pressure_pa=pressure_pa,
        forces=[ShellForce(node=i, force_n=tuple(force)) for i,force in enumerate(forces) if np.any(force)])


def shell_loads(case):
    """Consistent original-node forces, including pressure on the midsurface."""
    forces = np.zeros((len(case.nodes),3))
    for load in case.forces: forces[load.node] += load.force_n
    points = np.asarray(case.nodes)
    for row in case.quads:
        xyz = points[list(row)]
        for i,x in enumerate(G):
            for j,y in enumerate(G):
                n, derivative = shape8(x,y)
                tangent = xyz.T@derivative
                forces[list(row)] -= n[:,None]*np.cross(tangent[:,0],tangent[:,1])*case.pressure_pa*W[i]*W[j]
    return forces
