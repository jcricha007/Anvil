"""Four-node rectangular Reissner–Mindlin plate with edge-interpolated shear."""
import numpy as np

from .coreweave_sandwich_zone import Sandwich, prepare
from .coreweave_panel import grid
from .coreweave_flat import assemble, equilibrium
from .coreweave_review import digest


def strain(x,y,h,k):
    # u,v,w and director components bx,by. Tie shear at edge midpoints.
    b = np.zeros((8,20))
    for i,(r,s) in enumerate(((0,0),(1,0),(1,1),(0,1))):
        a = 5*i
        nx,ny = (x if r else 1-x),(y if s else 1-y)
        dx,dy = (2*r-1)*ny/h,(2*s-1)*nx/k
        b[:3,a:a+2] = b[3:6,a+3:a+5] = [[dx,0],[0,dy],[dy,dx]]
        b[6:,a+2:a+5] = [[dx,ny/2,0],[dy,0,nx/2]]
    return b


def solve(raw,setup,case,policy=None):
    if policy:
        raise ValueError('Sandwich strength is unassessed. Leave policy empty.')
    p = Sandwich.model_validate(setup)
    data = prepare(raw,p)
    nodes,cells,xy = grid(p)
    h,k = p.length_m/p.nx,p.width_m/p.ny
    c = np.zeros((8,8))
    c[:6,:6] = data['abd']
    c[6:,6:] = data['shear_n_m']
    strip = p.mode=='free-moment-strip'
    if strip:
        if (abs(c[:3,3:6]).max()>1e-8*c[0,0]*data['thickness_m'] or
                abs(c[3:5,5]).max()>1e-8*c[3,3] or abs(c[6,7])>1e-8*c[6,6]):
            raise ValueError('Strip reference requires symmetric uncoupled skins and aligned shear.')
        # Condense the free transverse moment in the uniform strip limit.
        ratio = c[4,3]/c[4,4]
        c[3,3] -= ratio*c[3,4]
        c[4,3] = c[3,4] = 0.
    g = (1+np.array([-1,1])/np.sqrt(3))/2
    points = [(strain(x,y,h,k),x,y) for y in g for x in g]
    weight = h*k/4
    local = sum(b.T@c@b*weight for b,_,_ in points)
    stiffness,indices = assemble(cells,[local]*len(cells),5,len(nodes))
    stride = p.ny+1
    mid = p.nx//2*stride+np.arange(stride)
    load = np.zeros((len(nodes),5))
    load[mid,2] = p.force_n/p.ny
    load[mid[[0,-1]],2] /= 2
    # Pin three in-plane rigid modes. Simply support both x ends in w.
    edges = np.r_[np.arange(stride),len(nodes)-stride+np.arange(stride)]
    fixed = np.r_[0,1,5*(len(nodes)-stride)+1,5*edges+2]
    u,reaction = equilibrium(stiffness,load.ravel(),fixed,0.)
    disp = u.reshape(-1,5)
    supports = reaction.reshape(-1,5)[edges,2].reshape(2,stride).sum(axis=1)
    delta = float(load.ravel()@u/p.force_n)
    if delta<=0 or abs(disp[:,2]).max()>.05*p.length_m or abs(disp[:,3:]).max()>.1:
        raise ValueError('Outside small-displacement panel limits.')
    results,rows = [],{}
    face_work = core_work = 0.
    a = np.deg2rad(p.ribbon_deg)
    material_axes = np.array([[np.cos(a),np.sin(a)],[-np.sin(a),np.cos(a)]])
    for i,ids in enumerate(indices):
        for j,(b,x,y) in enumerate(points):
            eps = b@u[ids]
            stress = c@eps
            face_work += float(eps[:6]@stress[:6])*weight
            core_work += float(eps[6:]@stress[6:])*weight
            if strip:
                eps[4] = -ratio*eps[3]
            actions = stress[6:]/data['thickness_m']
            faces = []
            for ply in data['layers']:
                for face,z in zip(('negative_z','positive_z'),ply['bounds_m']):
                    value = np.array(ply['local'])@(eps[:3]+z*eps[3:6])
                    faces.append(dict(ply_id=ply['ply_id'],side=ply['side'],face=face,
                                      z_m=z,stress_pa=value.tolist(),peak_pa=float(max(abs(value)))))
            row = dict(zone_id=data['zone_id'],case=case,element=i+1,station=j+1,
                       xy_m=(xy[cells[i,0]]+[x*h,y*k]).tolist(),utilization=None,
                       core_lt_wt_pa=(material_axes@actions).tolist(),core_xy_pa=actions.tolist(),
                       **max(faces,key=lambda v:v['peak_pa']))
            results.append(dict(row,faces=faces,resultants=stress.tolist()))
            key = str(i+1)
            if key not in rows or row['peak_pa']>rows[key]['peak_pa']:
                rows[key] = row
    force = float(max(abs(supports+p.force_n/2))/p.force_n)
    energy = abs((face_work+core_work)/(p.force_n*delta)-1)
    if not max(force,energy)<1e-4:
        raise ValueError('Panel reactions or energy failed.')
    summary = dict(mass_kg=data['mass_kg'],midspan_mm=delta*1000,
                   face_mm=face_work/p.force_n*1000,core_mm=core_work/p.force_n*1000,
                   reactions_n=supports.tolist(),platen_m=data['platen_shortening_m'],
                   force_error=force,energy_error=energy)
    if strip:
        from oxcart_coreweave.strip_fe import _mesh
        ei,ga = c[3,3]*p.width_m,c[6,6]*p.width_m
        reference = _mesh(128,p.length_m,ei,ga,p.force_n)
        summary.update(closed_bending_mm=1000*p.force_n*p.length_m**3/(48*ei),
                       closed_shear_mm=1000*p.force_n*p.length_m/(4*ga),
                       refined_strip_mm=reference['midspan_mm'])
    report = dict(scope='Bonded sandwich · '+p.mode+' · strength unassessed',cases={case:digest(setup)},
                  geometry=data['geometry'],schedules={data['zone_id']:data['schedule']},
                  corners_m=nodes[cells].tolist(),chart_m=xy[cells].tolist(),
                  elements=list(range(1,len(cells)+1)),rows=rows,summary=summary)
    return dict(map=report,stations=results,section=data,displacements=disp.tolist(),
                reactions=reaction.tolist())
