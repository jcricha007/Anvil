"""Conforming curved skin/rib/spar assemblies with explicit shell directors."""
from typing import Literal
import numpy as np
from pydantic import Field, FiniteFloat, StrictInt, model_validator
from .models import Record, Material
from .shell_models import ShellForce, shape8, EDGE_NODES, G, W

Vector = tuple[FiniteFloat, FiniteFloat, FiniteFloat]
Quad = tuple[StrictInt, StrictInt, StrictInt, StrictInt, StrictInt, StrictInt, StrictInt, StrictInt]


class AirframeShellPatch(Record):
    name: str = Field(min_length=1, max_length=80, pattern=r'^[A-Za-z][A-Za-z0-9_-]*$')
    role: Literal['skin', 'rib', 'spar']
    elements: list[StrictInt] = Field(min_length=1, max_length=5000)
    material: Material
    thickness_m: FiniteFloat = Field(gt=0)
    pressure_pa: FiniteFloat = 0.


class AirframeShellJoint(Record):
    name: str = Field(min_length=1, max_length=80)
    patches: tuple[str, str]
    nodes: list[StrictInt] = Field(min_length=3, max_length=20000)


class AirframeShellCase(Record):
    schema_version: Literal['1.0'] = '1.0'
    kind: Literal['airframe_shell'] = 'airframe_shell'
    units: Literal['SI'] = 'SI'
    name: str = Field(default='Curved airframe shell', min_length=1, max_length=120)
    nodes: list[Vector] = Field(min_length=8, max_length=20000)
    quads: list[Quad] = Field(min_length=1, max_length=5000)
    # Explicit unit directors for each (element, original node); zero offset.
    directors: list[tuple[Vector, Vector, Vector, Vector, Vector, Vector, Vector, Vector]] = Field(min_length=1, max_length=5000)
    patches: list[AirframeShellPatch] = Field(min_length=1, max_length=32)
    joints: list[AirframeShellJoint] = Field(default_factory=list, max_length=64)
    clamped_nodes: list[StrictInt] = Field(min_length=3, max_length=20000)
    forces: list[ShellForce] = Field(default_factory=list, max_length=20000)

    @model_validator(mode='after')
    def conforming_assembly(self):
        xyz = np.asarray(self.nodes); span = float(np.ptp(xyz, axis=0).max())
        if not np.isfinite(span) or span <= 0 or len(set(self.nodes)) != len(xyz):
            raise ValueError('Shell nodes must be unique and span a finite geometry.')
        ne = len(self.quads)
        if len(self.directors) != ne: raise ValueError('Provide eight directors for every element.')
        normal = np.asarray(self.directors)
        if np.max(abs(np.linalg.norm(normal, axis=2)-1)) > 1e-10: raise ValueError('Shell directors must have unit length.')
        names = [p.name for p in self.patches]
        if len(set(s.lower() for s in names)) != len(names): raise ValueError('Patch names must be unique.')
        assignment = np.full(ne, -1, int)
        for p, patch in enumerate(self.patches):
            if len(patch.material.name)>120: raise ValueError('Material names are bounded to 120 characters.')
            if not 1e-6 <= patch.thickness_m/span <= .1: raise ValueError('Shell thickness/span must lie in [1e-6,0.1].')
            for e in patch.elements:
                if not 0 <= e < ne or assignment[e] != -1: raise ValueError('Every element must belong to exactly one named patch.')
                assignment[e] = p
        if np.any(assignment < 0): raise ValueError('Every element must belong to a named patch.')
        fixed = self.clamped_nodes
        if len(set(fixed)) != len(fixed) or min(fixed) < 0 or max(fixed) >= len(xyz): raise ValueError('Invalid clamped node IDs.')
        if any(not 0 <= f.node < len(xyz) for f in self.forces): raise ValueError('Invalid loaded node ID.')
        edge_map, nodes_used, corners, mids, unique = {}, set(), set(), set(), set()
        connections = [set() for _ in self.quads]
        node_elements = [[] for _ in xyz]
        for e, row in enumerate(self.quads):
            if len(set(row)) != 8 or min(row) < 0 or max(row) >= len(xyz): raise ValueError('Invalid S8 connectivity.')
            key = tuple(sorted(row))
            if key in unique: raise ValueError('Duplicate shell element.')
            unique.add(key); nodes_used.update(row); corners.update(row[:4]); mids.update(row[4:])
            for j, node in enumerate(row): node_elements[node].append((e,j))
            for a,b,m in EDGE_NODES:
                edge_map.setdefault(tuple(sorted((row[a],row[b]))), []).append((e,row[a],row[b],row[m]))
            for r in (*G,-1.,1.):
                for s in (*G,-1.,1.):
                    n, dn = shape8(r,s); tangent = xyz[list(row)].T @ dn
                    cross = np.cross(tangent[:,0], tangent[:,1]); director = n @ normal[e]
                    measure = np.dot(cross,director)
                    if not np.isfinite(measure) or measure <= span**2*1e-12:
                        raise ValueError('Shell surface folds, reverses, or has a singular Jacobian.')
        if nodes_used != set(range(len(xyz))) or corners & mids: raise ValueError('Unused nodes or incompatible corner/midside roles.')
        pair_nodes = {}
        for members in edge_map.values():
            if len(members) > 4 or len({a[3] for a in members}) != 1: raise ValueError('Nonconforming or excessive shell edge incidence.')
            for a in members:
                for b in members:
                    if a[0] >= b[0]: continue
                    connections[a[0]].add(b[0]); connections[b[0]].add(a[0])
                    pa,pb = assignment[[a[0],b[0]]]
                    if pa == pb:
                        if (a[1],a[2]) != (b[2],b[1]): raise ValueError('Patch element orientations disagree.')
                    else:
                        pair_nodes.setdefault(tuple(sorted((names[pa],names[pb]))),set()).update(a[1:])
        visited, todo = set(), [0]
        while todo:
            e = todo.pop()
            if e not in visited: visited.add(e); todo.extend(connections[e]-visited)
        if len(visited) != ne: raise ValueError('Assembly must be connected by full common-node edges, not point contacts or ties.')
        declared = {}
        if len({j.name for j in self.joints}) != len(self.joints): raise ValueError('Joint names must be unique.')
        for joint in self.joints:
            key = tuple(sorted(joint.patches))
            if key in declared or key not in pair_nodes or len(set(joint.nodes)) != len(joint.nodes): raise ValueError('Invalid or duplicate declared joint.')
            declared[key] = set(joint.nodes)
        if declared != pair_nodes: raise ValueError('Declare the exact shared-edge nodes for every pair of joined patches.')
        for node,entries in enumerate(node_elements):
            for i,(a,j) in enumerate(entries):
                for b,k in entries[i+1:]:
                    distance = np.linalg.norm(normal[a,j]-normal[b,k])
                    if assignment[a] == assignment[b] and distance > 1e-10:
                        raise ValueError('A smooth patch must use the same director at each shared node.')
                    if 1e-10 < distance < .02:
                        raise ValueError('Distinct joint directors must differ by at least 1.15 degrees; implicit normal averaging is unsupported.')
                    if assignment[a] != assignment[b]:
                        pair = tuple(sorted((names[assignment[a]],names[assignment[b]])))
                        if pair not in pair_nodes or node not in pair_nodes[pair]: raise ValueError('Point-only patch contact is unsupported.')
                    ta=self.patches[assignment[a]].thickness_m; tb=self.patches[assignment[b]].thickness_m
                    if (distance>1e-10 or ta!=tb) and np.linalg.norm(np.cross(normal[a,j],normal[b,k]))<1e-3:
                        raise ValueError('Collinear shell knots from thickness steps or reversed directors are unsupported.')
        # Exact expanded H20 Jacobians, including curvature and thickness.
        from .shell_native import shape20
        expanded = expanded_geometry(self)
        for r in G:
            for s in G:
                for t in G:
                    _, dn = shape20((r,s,t))
                    det=np.linalg.det(np.einsum('eni,nj->eij',expanded,dn))
                    if not np.isfinite(det).all() or np.any(det <= 0):
                        raise ValueError('Curvature/thickness produces an inverted expanded shell.')
        return self


def element_patches(case):
    result = [None] * len(case.quads)
    for patch in case.patches:
        for e in patch.elements: result[e] = patch
    return result


def expanded_geometry(case):
    points = np.asarray(case.nodes)[np.asarray(case.quads)]
    thickness = np.array([p.thickness_m for p in element_patches(case)])[:,None,None]
    shift = np.asarray(case.directors)*thickness/2
    lo,hi = points-shift,points+shift
    return np.concatenate((lo[:,:4],hi[:,:4],lo[:,4:],hi[:,4:],points[:,:4]),axis=1)


def airframe_shell_loads(case):
    forces = np.zeros((len(case.nodes),3)); xyz = np.asarray(case.nodes)
    for force in case.forces: forces[force.node] += force.force_n
    for row,patch in zip(case.quads,element_patches(case)):
        for i,r in enumerate(G):
            for j,s in enumerate(G):
                n,dn = shape8(r,s); tangent = xyz[list(row)].T @ dn
                forces[list(row)] -= n[:,None]*np.cross(tangent[:,0],tangent[:,1])*patch.pressure_pa*W[i]*W[j]
    return forces


def airframe_shell_case(*, configuration='skin_spar', length_m=.5, width_m=.2, radius_m=.5, depth_m=.05,
                       skin_thickness_m=.002, web_thickness_m=.002, nx=4, ny=4, nz=2,
                       material=None, web_material=None, pressure_pa=0., tip_force_n=(0.,0.,-.1),
                       origin=(0.,0.,0.), axis_x=(1.,0.,0.), axis_y=(0.,1.,0.), name='Curved skin and spar'):
    """Cylinder sector with optional longitudinal spar and transverse end rib.

    Width is arc length; radius=0 selects a flat skin for convergence references.
    The end rib closes the x=length edge, the spar joins the skin centreline.
    All intersections use one actual common S8 edge/node set.
    """
    if configuration not in ('curved_skin','skin_spar','skin_rib','skin_rib_spar'): raise ValueError('Unknown airframe configuration.')
    if any(type(v) is not int or not 1 <= v <= 50 for v in (nx,ny,nz)) or ny%2: raise ValueError('Use 1..50 elements per direction and an even skin width count.')
    dims = np.array([length_m,width_m,depth_m,skin_thickness_m,web_thickness_m,radius_m],float)
    if not np.isfinite(dims).all() or np.any(dims[:5]<=0) or radius_m < 0: raise ValueError('Geometry dimensions must be positive; radius may be zero for flat skin.')
    if radius_m and width_m/radius_m > np.pi: raise ValueError('Cylinder sectors are bounded to 180 degrees.')
    if radius_m and depth_m >= radius_m/2: raise ValueError('Web depth must be smaller than half the curvature radius.')
    origin,xaxis,yaxis = [np.asarray(v,float) for v in (origin,axis_x,axis_y)]
    if any(v.shape!=(3,) for v in (origin,xaxis,yaxis)) or not np.isfinite(np.r_[origin,xaxis,yaxis]).all(): raise ValueError('Invalid Cartesian frame.')
    if min(np.linalg.norm(xaxis),np.linalg.norm(yaxis)) == 0: raise ValueError('Frame axes cannot be zero.')
    xaxis=xaxis/np.linalg.norm(xaxis); yaxis=yaxis/np.linalg.norm(yaxis)
    if abs(xaxis@yaxis)>1e-10: raise ValueError('Frame axes must be perpendicular.')
    frame=np.column_stack((xaxis,yaxis,np.cross(xaxis,yaxis)))
    material=material or Material(name='Skin isotropic',young_modulus_pa=70e9,poisson_ratio=.3)
    web_material=web_material or material
    nodes,quads,directors,patches=[],[],[],[]; lookup={}; patch_nodes={}
    def skin(v):
        angle=(v-.5)*width_m/radius_m if radius_m else 0.
        return (radius_m*np.sin(angle),radius_m*(np.cos(angle)-1)) if radius_m else ((v-.5)*width_m,0.)
    def node(point):
        key=tuple(np.round(point/max(length_m,width_m,depth_m),13))
        if key not in lookup: lookup[key]=len(nodes); nodes.append(tuple(origin+frame@point))
        return lookup[key]
    def add_patch(label,role,na,nb,position,normal,thickness,mat,pressure=0.):
        table={}; normal_table={}; start=len(quads)
        for j in range(2*nb+1):
            for i in range(2*na+1):
                if i%2 and j%2: continue
                a,b=i/(2*na),j/(2*nb)
                table[i,j]=node(np.asarray(position(a,b))); normal_table[i,j]=tuple(frame@normal(a,b))
        for j in range(nb):
            for i in range(na):
                keys=[(2*i+a,2*j+b) for a,b in ((0,0),(2,0),(2,2),(0,2),(1,0),(2,1),(1,2),(0,1))]
                quads.append(tuple(table[k] for k in keys)); directors.append(tuple(normal_table[k] for k in keys))
        patches.append(AirframeShellPatch(name=label,role=role,elements=list(range(start,len(quads))),material=mat,thickness_m=thickness,pressure_pa=pressure))
        patch_nodes[label]=set(table.values()); return table
    skin_table=add_patch('skin','skin',nx,ny,lambda a,b:(a*length_m,*skin(b)),
        lambda a,b:np.array((0.,np.sin((b-.5)*width_m/radius_m),np.cos((b-.5)*width_m/radius_m))) if radius_m else np.array((0.,0.,1.)),skin_thickness_m,material,pressure_pa)
    if 'spar' in configuration:
        add_patch('spar','spar',nx,nz,lambda a,b:(a*length_m,0.,-b*depth_m),lambda a,b:np.array((0.,1.,0.)),web_thickness_m,web_material)
    if 'rib' in configuration:
        add_patch('rib','rib',ny,nz,lambda a,b:(length_m,skin(a)[0],skin(a)[1]-b*depth_m),lambda a,b:np.array((-1.,0.,0.)),web_thickness_m,web_material)
    joints=[]
    for i,a in enumerate(patches):
        for b in patches[i+1:]:
            shared=sorted(patch_nodes[a.name]&patch_nodes[b.name])
            if shared: joints.append(AirframeShellJoint(name=a.name+'_'+b.name,patches=(a.name,b.name),nodes=shared))
    local=(np.asarray(nodes)-origin)@frame
    tip=np.asarray(tip_force_n,float)
    if tip.shape!=(3,) or not np.isfinite(tip).all(): raise ValueError('Tip force must be a finite global 3-vector.')
    loads=np.zeros((len(nodes),3))
    for j in range(ny):
        for k,w in ((0,1/6),(1,4/6),(2,1/6)): loads[skin_table[2*nx,2*j+k]] += tip*w/ny
    return AirframeShellCase(name=name,nodes=nodes,quads=quads,directors=directors,patches=patches,joints=joints,
        clamped_nodes=np.flatnonzero(abs(local[:,0])<length_m*1e-10).tolist(),
        forces=[ShellForce(node=i,force_n=tuple(f)) for i,f in enumerate(loads) if np.any(f)])


AIRFRAME_SHELL_DRAFT_DEFAULTS=dict(name='Curved skin and spar',configuration='skin_spar',length='0.5',width='0.2',radius='0.5',depth='0.05',
    skin_thickness='0.002',web_thickness='0.002',nx='4',ny='4',nz='2',E='7e10',nu='0.3',web_E='7e10',web_nu='0.3',
    pressure='0',tip='0,0,-0.1',origin='0,0,0',axis_x='1,0,0',axis_y='0,1,0')


def validate_airframe_shell_document(value):
    if not isinstance(value,dict) or set(value)!={'format','version','fields'} or value.get('format')!='anvil-airframe-shell-draft' or type(value.get('version')) is not int or value['version']!=1:
        raise ValueError('Invalid airframe shell draft envelope.')
    fields=value['fields']
    if not isinstance(fields,dict) or set(fields)!=set(AIRFRAME_SHELL_DRAFT_DEFAULTS): raise ValueError('Invalid airframe shell draft fields.')
    if any(not isinstance(v,str) or len(v)>1024 or '\0' in v for v in fields.values()): raise ValueError('Draft fields must be text up to 1024 characters without NUL.')
    return dict(format=value['format'],version=1,fields=fields.copy())


def case_from_airframe_shell_document(value):
    f=validate_airframe_shell_document(value)['fields']
    def vector(key):
        result=tuple(float(v.strip()) for v in f[key].split(','))
        if len(result)!=3: raise ValueError(key+' must contain three comma-separated numbers.')
        return result
    return airframe_shell_case(configuration=f['configuration'],name=f['name'],
        **{k+'_m':float(f[k]) for k in ('length','width','radius','depth','skin_thickness','web_thickness')},
        **{k:int(f[k]) for k in ('nx','ny','nz')},
        material=Material(name='Skin isotropic',young_modulus_pa=float(f['E']),poisson_ratio=float(f['nu'])),
        web_material=Material(name='Web isotropic',young_modulus_pa=float(f['web_E']),poisson_ratio=float(f['web_nu'])),
        pressure_pa=float(f['pressure']),tip_force_n=vector('tip'),**{k:vector(k) for k in ('origin','axis_x','axis_y')})
