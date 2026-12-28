"""Force-based curved elements with uniform generator constraints."""
import numpy as np

from .coreweave_surface import Sector, surface, axes, position
from .coreweave_review import digest
from .coreweave_screen import screen, section_request
from .composite_laminate_zones import _read, zone_draft
from .composite_laminates import laminate_stiffness


def developed(raw, p):
    """Build a section in developed coordinates. Only used for constitutive evaluation."""
    from oxcart_coreweave.geometry_project import GeometryProject, encode_project
    from oxcart_coreweave.step_preview import StepPreview, PreviewFace
    from oxcart_coreweave.fiber_frame import make_frame
    original = _read(raw)
    x,y = 1000*p.arc_m,1000*p.width_m
    face = PreviewFace(1,((0,0,0),(x,0,0),(x,y,0),(0,y,0)),((0,1,2),(0,2,3)))
    preview = StepPreview('developed.stl',digest([x,y]),'cylindrical development',(face,))
    stack = original.layups[p.zone]
    for ply in stack['plies']:
        ply['angle_deg'] = (ply['angle_deg']+p.fiber_deg+180)%360-180
    proj = GeometryProject(preview,{1:p.zone},{p.zone:stack},identities={p.zone:original.identities[p.zone]},
                           frames={p.zone:make_frame([face],[1,0,0])})
    return zone_draft(encode_project(proj),p.zone)


def motion(p, strains):
    """Integrate section stretch and rotation from the fixed generator."""
    axis = axes(p,0)[:,1]
    u = np.zeros((p.nx+1,3))
    rotation = np.zeros(p.nx+1)
    # Each circumferential integration point appears once per axial cell.
    for point, (extension, curvature) in strains:
        i = (point["element"]-1)//p.ny
        ds = point["weight_m2"]/p.width_m
        s = point["s_m"]
        end = (i+1)*p.arc_m/p.nx
        chord = (end-s)*np.sinc((end-s)/(2*np.pi*p.radius_m))*axes(p,(s+end)/2)[:,0]
        u[i+1] += ds*(extension*np.asarray(point["axes"][0])+curvature*np.cross(axis,chord))
        rotation[i+1] += ds*curvature
    h = p.arc_m/p.nx
    for i in range(p.nx):
        chord = h*np.sinc(h/(2*np.pi*p.radius_m))*axes(p,(i+.5)*h)[:,0]
        u[i+1] += u[i]+rotation[i]*np.cross(axis,chord)
        rotation[i+1] += rotation[i]
    if (np.max(np.linalg.norm(u,axis=1)) > .05*p.arc_m or max(abs(rotation)) > .05
            or not np.isfinite(u).all() or not np.isfinite(rotation).all()):
        raise ValueError("Sector movement exceeds linear limits.")
    nodes = np.arange((p.nx+1)*(p.ny+1)).reshape(p.nx+1,p.ny+1)
    cells = nodes[:-1,:-1].reshape(-1,1)+np.array([0,p.ny+1,p.ny+2,1])
    return dict(translations_m=np.repeat(u,p.ny+1,axis=0).tolist(),
                rotations_rad=np.repeat(rotation,p.ny+1).tolist(),
                connectivity=cells.tolist(), displacement_frame="global")


def solve(raw,setup,case,policy=None):
    from .coreweave_radial import Radial, Distribution
    radial = setup.get("version") == "coreweave-radial-1" if isinstance(setup,dict) else isinstance(setup,Radial)
    p = (Radial if radial else Sector).model_validate(setup)
    grid = surface(raw,p)
    dist = Distribution(p) if radial else None
    draft = developed(raw,p)
    req = section_request(draft,[0]*6)
    a,b,d,z = laminate_stiffness(req)
    abd = np.block([[a,b],[b,d]])
    if min(p.radius_m,p.arc_m)<20*(z[-1]-z[0]):
        raise ValueError('Use a thin sector.')
    # N_s and M_s are the free resultants. The other four strains vanish.
    compliance = np.linalg.inv(abd[np.ix_([0,3],[0,3])])
    basis = axes(p,0)
    force = np.asarray(p.tip_force_n)
    if not radial and (abs(force@basis[:,1])>1e-10 or (not np.any(force) and not p.tip_moment_nm)):
        raise ValueError('Supply nonzero actions in the circumferential plane.')
    rows = []
    strains = []
    response = np.zeros(4)
    energy = 0.
    load = np.r_[force,p.tip_moment_nm]
    for point in grid['stations']:
        s = point['s_m']
        # Integral of the tangent over the remaining arc, stable in the flat limit.
        length = p.arc_m-s
        arm = length*np.sinc(length/(2*np.pi*p.radius_m))*axes(p,s+length/2)[:,0]
        h = np.array([np.r_[point['axes'][0],0],np.r_[np.cross(basis[:,1],arm),1]])
        reduced = compliance @ (dist.loads(s) if radial else h @ load/p.width_m)
        strains.append((point,reduced))
        strain = np.zeros(6)
        strain[[0,3]] = reduced
        if abs(reduced[0])+z[-1]*abs(reduced[1])>.01:
            raise ValueError('Extreme fiber strain exceeds 1%.')
        resultants = abd @ strain
        response += point['weight_m2']/p.width_m*(h.T@reduced)
        energy += point['weight_m2']*float(strain@resultants)/2
        rows.append(dict(point,case=case,zone=p.zone,zone_id=grid['zone_id'],loads=resultants.tolist()))
    if (abs(response[3])>.05 or np.linalg.norm(response[:3])>.05*p.arc_m
            or (not radial and not np.isclose(energy,response@load/2,rtol=1e-7,atol=0))):
        raise ValueError('Curved energy or small displacement check failed.')
    source = dict(mesh=grid['mesh'],solver='constrained-arc-1',schedule=grid['schedule'],
                  geometry=grid['geometry'],request=digest(grid['setup']))
    if p.version == "coreweave-sector-2":
        source["solver"] = "constrained-arc-2"
    if radial:
        source["solver"] = p.version
        for s in dist.lengths:
            eps,k = compliance @ dist.loads(s)
            if abs(eps)+z[-1]*abs(k) > .01:
                raise ValueError("Extreme fiber strain exceeds 1%.")
    field = dict(kind='Constrained cylindrical laminate',drafts={p.zone:draft},case=case,rows=rows,
                 elements=list(range(1,len(grid['corners_m'])+1)),source=source,corners_m=grid['corners_m'])
    report = screen(field,**(policy or {}))
    report.update(chart_m=grid['chart_m'],geometry=grid['geometry'],schedules={grid['zone_id']:grid['schedule']},
                  summary=dict(tip_m=response[:3].tolist(),rotation_rad=float(response[3]),energy_j=energy))
    arm = position(p,p.arc_m,0)-position(p,0,0)
    if radial or p.version == "coreweave-sector-2":
        data = motion(p,strains)
        tip = np.r_[data["translations_m"][-1],data["rotations_rad"][-1]]
        if not np.allclose(tip,response,rtol=1e-7,atol=1e-12):
            raise ValueError("Inconsistent sector end response.")
        report.update(data)
        mass = p.arc_m*p.width_m*sum(q.thickness_m*req.materials[q.material].density_kg_m3 for q in req.plies)
        report["summary"].update(mass_kg=mass,reaction_n=(-force).tolist(),
            reaction_nm=(-np.cross(arm,force)-p.tip_moment_nm*basis[:,1]).tolist())
        if radial:
            audit = dist.audit()
            work = dist.external_work(data,compliance)
            error = abs(work-2*energy)/max(2*energy,1e-30)
            if not energy > 0 or not error < 1e-4:
                raise ValueError("Pressure work check failed. Refine the arc grid.")
            reactions = dict(reaction_n=(-np.asarray(audit["force_n"])).tolist(),
                             reaction_nm=(-np.asarray(audit["moment_nm"])).tolist())
            report["summary"].update(pressure=audit,work_j=work,work_error=error,**reactions)
            return dict(map=report,field=field,**reactions)
    return dict(map=report,field=field,reaction_n=(-force).tolist(),
                reaction_nm=(-np.cross(arm,force)-p.tip_moment_nm*basis[:,1]).tolist())
