"""Linear thin rectangular plate assembly on a checked ANVIL airframe case.

Project S8 edge loads to corners conserving force and first moment. Couple
translations and physical rotations at shared corners. Keep the Hermite
mixed derivative local to each patch. This is a separate discretization.
"""
from collections import defaultdict
from hashlib import sha256
import numpy as np
from scipy.sparse import coo_matrix
from scipy.linalg import block_diag

from oxcart_coreweave.geometry_project import decode_project
from .airframe_shell_models import AirframeShellCase, airframe_shell_loads
from .composite_laminates import laminate_stiffness
from .coreweave_field import regions
from .coreweave_flat import equilibrium
from .coreweave_panel import quadrature, element
from .coreweave_screen import section_request, screen
from .coreweave_review import digest
from .io import case_digest


def sections(raw, case, bindings):
    project = decode_project(raw)
    labels = [z for group in bindings.values() for z in group]
    if (not labels or len(set(labels)) != len(labels) or set(labels) != set(project.layups)
            or set(bindings)-{p.name for p in case.patches}
            or any(p.role == "skin" and p.name not in bindings for p in case.patches)):
        raise ValueError("Map every skin and every scheduled zone exactly once.")
    nodes = np.asarray(case.nodes)
    elements, drafts = {}, {}
    for patch in case.patches:
        name, t = patch.name, patch.thickness_m
        xyz = nodes[np.asarray(case.quads)[patch.elements]]
        corners = xyz[:, :4]
        mid = (corners+np.roll(corners, -1, axis=1))/2
        if not np.allclose(mid, xyz[:, 4:], rtol=0, atol=1e-10):
            raise ValueError("Use straight shell edges.")
        if name in bindings:
            group, owners = regions(raw, bindings[name], corners)
            drafts.update(group)
        else:
            owners = [None]*len(patch.elements)
        frame = None
        for index, zone, points in zip(patch.elements, owners, corners):
            a, b, c, d = points
            h, k = np.linalg.norm(b-a), np.linalg.norm(d-a)
            x, y = (b-a)/h, (d-a)/k
            z = np.cross(x, y)
            axes = np.array([x, y, z])
            if frame is None:
                frame = axes
            if (abs(x@y) > 1e-8 or np.linalg.norm(b+d-a-c) > 1e-9 or
                    np.max(abs(axes-frame)) > 1e-8 or
                    np.max(abs(np.asarray(case.directors[index])-z)) > 1e-8):
                raise ValueError("Use consistently oriented rectangular planar patches.")
            if zone is not None:
                req = section_request(drafts[zone], [0]*6)
                section = req.origin.section
                if not np.allclose([section.x, section.y, section.z], axes, rtol=0, atol=1e-8):
                    raise ValueError("Align the zone frame with the patch. Set fiber angles in the stack.")
                A, B, D, heights = laminate_stiffness(req)
                if abs(heights[-1]-heights[0]-t) > 1e-9:
                    raise ValueError("Zone thickness differs from the ANVIL shell.")
                stiffness = np.block([[A, B], [B, D]])
            else:
                mat = patch.material
                v = mat.poisson_ratio
                q = mat.young_modulus_pa/(1-v*v)*np.array([[1,v,0],[v,1,0],[0,0,(1-v)/2]])
                stiffness = block_diag(q*t, q*t**3/12)
            elements[index] = (name, zone, axes, h, k, stiffness)
        if min(np.ptp(corners.reshape(-1, 3) @ frame[:2].T, axis=0)) < 20*t:
            raise ValueError("Each patch must span at least 20 thicknesses.")
    return elements, drafts


def solve(raw, model, bindings, policy=None):
    case = AirframeShellCase.model_validate(model)
    if len(case.quads) > 1000:
        raise ValueError("Reduce to at most 1000 elements for interactive review.")
    elements, drafts = sections(raw, case, bindings)
    nodes = np.asarray(case.nodes)
    forces = airframe_shell_loads(case)
    edges, tangents, twists = {}, defaultdict(list), {}
    for i, quad in enumerate(case.quads):
        name, _, axes, *_ = elements[i]
        for j, node in enumerate(quad[:4]):
            tangents[node].extend(axes[:2])
            twists[name, node] = None
            pair = tuple(sorted((node, quad[(j+1)%4])))
            if edges.setdefault(quad[j+4], pair) != pair:
                raise ValueError("Nonconforming midside node.")
    clamp = set(case.clamped_nodes)
    if set(edges) & set(tangents):
        raise ValueError("Hanging node at a patch intersection.")
    for mid, (a, b) in edges.items():
        if (mid in clamp) != (a in clamp and b in clamp):
            raise ValueError("Clamp complete edges.")
        forces[a] += forces[mid]/2
        forces[b] += forces[mid]/2
    basis, offsets, fixed, count = {}, {}, [], 0
    for node, directions in tangents.items():
        _, s, v = np.linalg.svd(directions, full_matrices=False)
        basis[node] = v[s > 1e-8]
        offsets[node] = count
        count += 3+len(basis[node])
        if node in clamp:
            fixed.extend(range(offsets[node], count))
    for key in twists:
        twists[key] = count
        if key[1] in clamp:
            fixed.append(count)
        count += 1
    load = np.zeros(count)
    for node, offset in offsets.items():
        load[offset:offset+3] = forces[node]
    ii, jj, vv, local = [], [], [], []
    for i, quad in enumerate(case.quads):
        name, zone, axes, h, k, abd = elements[i]
        blocks, ids = [], []
        for n in quad[:4]:
            # w,x = -rotation_y and w,y = rotation_x.
            rot = np.stack([-axes[1], axes[0]]) @ basis[n].T
            blocks.append(block_diag(axes, rot, 1.))
            ids.extend(range(offsets[n], offsets[n]+3+len(basis[n])))
            ids.append(twists[name, n])
        transform = block_diag(*blocks)
        points = quadrature(h, k)
        matrix = transform.T @ element(abd, points) @ transform
        ii.extend(np.repeat(ids, len(ids)))
        jj.extend(np.tile(ids, len(ids)))
        vv.extend(matrix.ravel())
        local.append((ids, transform, points))
    stiffness = coo_matrix((vv, (ii, jj)), shape=(count, count)).tocsr()
    fixed = np.array(fixed, int)
    u, reaction = equilibrium(stiffness, load, fixed, np.zeros(len(fixed)))
    total, moment = np.zeros(3), np.zeros(3)
    scale, span = 0., np.ptp(nodes, axis=0).max()
    displacements, supports = {}, {}
    for n, start in offsets.items():
        f = reaction[start:start+3]
        m = reaction[start+3:start+3+len(basis[n])] @ basis[n]
        total += f+forces[n]
        moment += np.cross(nodes[n]-nodes[0], f+forces[n])+m
        scale += np.linalg.norm(forces[n])+np.linalg.norm(f)+np.linalg.norm(m)/span
        displacements[str(n)] = u[start:start+3].tolist()
        if n in clamp:
            supports[str(n)] = dict(force_n=f.tolist(), moment_nm=m.tolist())
    peak = float(np.max(np.linalg.norm(list(displacements.values()), axis=1)))
    if peak > .05*span or scale <= 0:
        raise ValueError("Outside small displacement limits or unloaded.")
    rows, corners, ids_checked, energies = [], [], [], defaultdict(float)
    for i, (ids, transform, points) in enumerate(local):
        name, zone, axes, h, k, abd = elements[i]
        d = transform @ u[ids]
        xyz = nodes[list(case.quads[i][:4])]
        if zone:
            ids_checked.append(i+1)
            corners.append(xyz.tolist())
        for station, (b, w, x, y) in enumerate(points, 1):
            e = b @ d
            q = abd @ e
            energies[name] += float(w*e@q/2)
            if zone:
                rows.append(dict(zone=zone, zone_id=drafts[zone]["origin"]["section"]["zone_id"],
                    element=i+1, station=station, axes=axes.tolist(), weight_m2=float(w),
                    position_m=(xyz[0]+x*h*axes[0]+y*k*axes[1]).tolist(),
                    loads=q.tolist(), case=case.name))
    energy = sum(energies.values())
    checks = dict(force=float(np.linalg.norm(total)/scale),
                  moment=float(np.linalg.norm(moment)/(scale*span)),
                  work=float(abs(energy-u@load/2)/max(energy, 1e-30)))
    if energy <= 0 or not all(v < 1e-5 for v in checks.values()):
        raise ValueError("Assembly equilibrium or virtual work failed.")
    source = dict(project=sha256(raw).hexdigest(), helix=decode_project(raw).provenance,
                  anvil=case_digest(case), bindings=bindings, solver="rectangular-plates-1",
                  mesh=digest([case.nodes, case.quads, case.directors]))
    field = dict(kind="Coupled airframe plates", case=case.name, source=source, drafts=drafts,
                 elements=ids_checked, corners_m=corners, rows=rows)
    report = screen(field, **(policy or {}))
    return dict(format="cw-airframe-1", source=source, shell=case.model_dump(mode="json"),
                map=report, translations_m=displacements, reactions=supports, peak_m=peak,
                energy_j=energy, patch_energy_j=dict(energies), checks=checks,
                scope="Static corner-coupled thin plates. Retained web properties unless mapped. "
                      "Inspect joint convergence. No local joint stress or native S8 qualification.")
