"""Conforming linear static panel with prescribed extension or end actions."""
import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.linalg import spsolve

from .coreweave_panel import Panel, grid, constitutive, quadrature, element, frame
from .coreweave_review import digest
from .coreweave_screen import screen


def equilibrium(stiffness, load, fixed, prescribed):
    free = np.setdiff1d(np.arange(load.size),fixed)
    u = np.zeros_like(load)
    u[fixed] = prescribed
    u[free] = spsolve(stiffness[free][:,free],(load-stiffness@u)[free])
    residual = stiffness@u-load
    support = np.zeros_like(load)
    support[fixed] = residual[fixed]
    scale = np.linalg.norm(load)+np.linalg.norm(support)
    if not np.isfinite(u).all() or scale <= 0 or np.linalg.norm(residual[free])/scale>1e-6:
        raise ValueError('Unbalanced or singular panel.')
    return u,support


def assemble(cells,matrices,ndof,n):
    indices = (ndof*cells[:,:,None]+np.arange(ndof)).reshape(len(cells),-1)
    size = indices.shape[1]
    k = coo_matrix((np.asarray(matrices).ravel(),
                   (indices.repeat(size,axis=1).ravel(), np.tile(indices,(1,size)).ravel())),
                   shape=(n*ndof,)*2).tocsr()
    return k,indices


def solve(raw, setup, case, policy=None, *, distributed=None):
    p = Panel.model_validate(setup)
    r = frame(p.axis_x,p.axis_y)
    nodes,cells,xy = grid(p)
    matrices,masses,drafts,owners = constitutive(raw,p)
    h,k = p.length_m/p.nx,p.width_m/p.ny
    points = quadrature(h,k)
    local = {name:element(c,points) for name,c in matrices.items()}
    stiffness,indices = assemble(cells,[local[name] for name in owners],6,len(nodes))
    forces = np.zeros((len(nodes),6))
    tip = np.arange(len(nodes)-p.ny-1,len(nodes))
    # Consistent end tractions, including slope work at the two outer corners.
    for a,b in zip(tip,tip[1:]):
        f = (r.T@p.tip_force_n)/p.ny
        m = p.tip_moment_nm/p.ny
        forces[[a,b],:3] += f/2
        forces[[a,b],3] -= m/2
        forces[[a,b],4] += np.array([1,-1])*k*f[2]/12
        forces[[a,b],5] -= np.array([1,-1])*k*m/12
    if distributed is not None:
        if np.any(forces) or p.extension_m is not None:
            raise ValueError("Do not combine pressure and end actions.")
        forces, audit = distributed
    fixed = np.arange(6*(p.ny+1))
    values = np.zeros(len(fixed))
    if p.extension_m is not None:
        if np.any(forces) or not p.extension_m:
            raise ValueError('Use extension alone or prescribe end actions.')
        fixed = np.r_[fixed,6*tip]
        values = np.r_[values,np.full(len(tip),p.extension_m)]
    elif not np.any(forces):
        raise ValueError('Missing loads.')
    u,support = equilibrium(stiffness,forces.ravel(),fixed,values)
    disp = u.reshape(-1,6)
    if np.max(abs(disp[:,:3])) > .05*p.length_m or np.max(abs(disp[:,3:5]))>.05:
        raise ValueError('Outside small displacement limits.')
    rows,energy,split = [],0.,dict.fromkeys(p.zones,0.)
    for i,(ids,name) in enumerate(zip(indices,owners)):
        section = drafts[name]['origin']['section']
        ue = u[ids]
        if i//p.ny == p.nx-1:
            split[name] += float((local[name]@ue)[[6,12]].sum())
        for j,(b,w,x,y) in enumerate(points):
            strain = b@ue
            resultants = matrices[name]@strain
            energy += float(strain@resultants)*w/2
            pos = nodes[cells[i,0]]+r@[x*h,y*k,0]
            rows.append(dict(zone=name,zone_id=section['zone_id'],case=case,element=i+1,station=j+1,
                position_m=pos.tolist(),weight_m2=float(w),axes=r.T.tolist(),loads=resultants.tolist()))
    total = support.reshape(-1,6)+forces
    moment = np.cross(np.c_[xy,np.zeros(len(xy))],total[:,:3]).sum(axis=0)
    moment += [total[:,4].sum(),-total[:,3].sum(),0]
    length = max(p.length_m,p.width_m)
    scale = np.linalg.norm(total[:,:3],axis=1).sum()+np.abs(total[:,3:5]).sum()/length
    work = float(total.ravel()@u)/2
    checks = dict(force=float(np.linalg.norm(total[:,:3].sum(axis=0))/scale),
                  moment=float(np.linalg.norm(moment)/(length*scale)),
                  energy=abs(work-energy)/max(energy,1e-30))
    if energy<=0 or not all(v<=1e-4 for v in checks.values()):
        raise ValueError('Panel equilibrium or energy check failed.')
    source = dict(mesh=digest([nodes.tolist(),cells.tolist()]),request=digest(p.model_dump(mode='json')),
                  stacks=digest(drafts),solver='BFS-1')
    if distributed is not None:
        source.update(solver="BFS-pressure-1", pressure=audit["source"])
    field = dict(kind='Flat coupled laminate',case=case,drafts=drafts,source=source,
                 rows=rows,corners_m=nodes[cells].tolist(),elements=list(range(1,len(cells)+1)))
    report = screen(field,**(policy or {}))
    report['chart_m'] = xy[cells].tolist()
    tip_mean = np.average(disp[tip,:3],axis=0,weights=[1]+[2]*(len(tip)-2)+[1])
    report['summary'] = dict(tip_m=(r@tip_mean).tolist(),split_n=split,
        mass_kg=sum(masses[name]*h*k for name in owners),energy_j=energy,checks=checks)
    if distributed is not None:
        report["summary"].pop("split_n")
        report["summary"].update(pressure=audit, reaction_n=(r@support.reshape(-1,6)[:, :3].sum(axis=0)).tolist())
        report["translations_m"] = (disp[:, :3]@r.T).tolist()
        report["connectivity"] = cells.tolist()
    return dict(map=report,field=field,displacements=disp.tolist(),reactions=support.reshape(-1,6).tolist(),
                loads=forces.tolist())
