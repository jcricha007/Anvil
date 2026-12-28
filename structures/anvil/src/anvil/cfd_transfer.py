"""Conservative WHISPER pressure -> C3D10 interface loads and native solve.

Interface interpolation H reproduces position and displacement. Loads use its
transpose, preserving resultant force, moment and discrete virtual work. This
first qualification is a coincident planar, convex patch with straight C3D10
edges. It deliberately rejects curved, offset and extrapolated interfaces.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import tempfile

import numpy as np
from scipy.spatial import ConvexHull
from scipy.sparse import csr_matrix

from .solids import SolidCase, SolidForce, FACES


def _canonical(value):
    return json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()


def _digest(value):
    return hashlib.sha256(_canonical(value)).hexdigest()


def _patch(points, triangles):
    x = np.asarray(points,dtype=float); t = np.asarray(triangles)
    if (x.ndim != 2 or x.shape[1] != 3 or len(x) < 3 or len(x) > 20000
        or t.ndim != 2 or t.shape[1] != 3 or not 1 <= len(t) <= 20000
        or t.dtype.kind not in 'iu' or not np.isfinite(x).all() or t.min() < 0 or t.max() >= len(x)):
        raise ValueError('Invalid or oversized pressure interface.')
    if len(np.unique(t))!=len(x) or len(np.unique(x,axis=0))!=len(x):
        raise ValueError('Interface points must be unique and all used by its triangles.')
    if len({tuple(sorted(row)) for row in t}) != len(t):
        raise ValueError('Duplicate interface triangle.')
    v = np.cross(x[t[:,1]]-x[t[:,0]],x[t[:,2]]-x[t[:,0]])
    areas = np.linalg.norm(v,axis=1)/2
    if np.any(areas <= 1e-14):
        raise ValueError('Degenerate interface triangle.')
    normal = v[0]/(2*areas[0]); scale = np.ptp(x,axis=0).max()
    if not np.allclose(v/(2*areas[:,None]),normal,atol=1e-8,rtol=0) or np.max(np.abs((x-x[0])@normal)) > max(scale*1e-9,1e-12):
        raise ValueError('This release requires a consistently oriented planar interface.')
    edges = {}
    for row in t:
        for a,b in zip(row,np.roll(row,-1)):
            edges.setdefault(tuple(sorted((a,b))),[]).append((a,b))
    if any(len(rows) > 2 or (len(rows) == 2 and rows[0] != rows[1][::-1]) for rows in edges.values()):
        raise ValueError('Interface is non-manifold or inconsistently oriented.')
    boundary = [rows[0] for rows in edges.values() if len(rows) == 1]
    following = dict(boundary)
    if not boundary or len(following) != len(boundary) or len({b for a,b in boundary}) != len(boundary):
        raise ValueError('Interface boundary must form one simple loop.')
    visited = set(); node = boundary[0][0]
    while node not in visited:
        visited.add(node)
        if node not in following: raise ValueError('Open interface boundary.')
        node = following[node]
    if len(visited) != len(boundary) or node != boundary[0][0]:
        raise ValueError('Interface holes and disconnected patches are unsupported.')
    axis = (x[t[0,1]]-x[t[0,0]]); axis /= np.linalg.norm(axis)
    xy = np.column_stack(((x-x[0])@axis,(x-x[0])@np.cross(normal,axis)))
    hull = ConvexHull(xy)
    area = float(areas.sum())
    if not np.isclose(hull.volume,area,rtol=1e-8,atol=1e-14):
        raise ValueError('Only a convex patch without overlap is supported.')
    # Every boundary edge must lie on the hull, preventing compensating gaps/overlap.
    for a,b in boundary:
        if not any(abs(np.dot(eq[:2],xy[a])+eq[2]) < scale*1e-8 and
                   abs(np.dot(eq[:2],xy[b])+eq[2]) < scale*1e-8 for eq in hull.equations):
            raise ValueError('Interface boundary differs from its convex footprint.')
    return x,t,normal,area


def build_operator(points, triangles, mesh, region, *, checkpoint=lambda: None):
    """Sparse quadratic displacement map (fluid vertices x all solid nodes)."""
    checkpoint()
    source, tri, normal, area = _patch(points,triangles)
    if region not in mesh.face_regions:
        raise ValueError('Choose an existing solid face region.')
    faces = np.asarray([[mesh.tetrahedra[e][i] for i in FACES[f-1]] for e,f in mesh.face_regions[region]])
    target = np.asarray(mesh.nodes); corners = sorted(set(faces[:,:3].ravel()))
    index = {n:i for i,n in enumerate(corners)}
    _,_,target_normal,target_area = _patch(target[corners],[[index[n] for n in row[:3]] for row in faces])
    if not np.allclose(normal,target_normal,atol=1e-8,rtol=0):
        raise ValueError('Fluid solid-outward normals do not agree with the target face normals.')
    if not np.isclose(area,target_area,rtol=1e-8,atol=1e-14):
        raise ValueError('Interface area/coverage mismatch.')
    scale = max(np.ptp(target[faces.ravel()],axis=0).max(),1e-6)
    tolerance = max(scale*1e-9,1e-12)
    xyz = target[faces]
    if np.max(np.abs(xyz[:,3:]-np.stack(((xyz[:,0]+xyz[:,1])/2,(xyz[:,1]+xyz[:,2])/2,(xyz[:,2]+xyz[:,0])/2),axis=1))) > tolerance:
        raise ValueError('Curved quadratic interface edges are not yet supported.')
    if np.max(np.abs((source-xyz[0,0])@normal)) > tolerance:
        raise ValueError('Interfaces are offset; automatic projection or unit conversion is forbidden.')
    # Bound work explicitly; broad-phase AABBs avoid a dense all-to-all operator.
    if len(source)*len(faces) > 50_000_000:
        raise ValueError('Interface search budget exceeded; use a smaller patch.')
    lower = xyz[:,:3].min(axis=1)-tolerance; upper = xyz[:,:3].max(axis=1)+tolerance
    edges = np.stack((xyz[:,1]-xyz[:,0],xyz[:,2]-xyz[:,0]),axis=2)
    inverse = np.linalg.pinv(edges)
    rows=[]; cols=[]; values=[]
    for i,p in enumerate(source):
        if i % 128 == 0: checkpoint()
        candidates = np.flatnonzero(np.all((p>=lower)&(p<=upper),axis=1))
        found = False
        for j in candidates:
            uv = inverse[j]@(p-xyz[j,0]); l = np.array([1-uv.sum(),*uv])
            if l.min() < -1e-9: continue
            n = np.r_[l*(2*l-1),4*l[0]*l[1],4*l[1]*l[2],4*l[2]*l[0]]
            if np.linalg.norm(n@xyz[j]-p) > tolerance: continue
            rows.extend([i]*6); cols.extend(faces[j]); values.extend(n); found=True; break
        if not found:
            raise ValueError(f'CFD point {i} is outside the structural interface; extrapolation is forbidden.')
    operator = csr_matrix((values,(rows,cols)),shape=(len(source),len(target)))
    if not np.allclose(operator@target,source,rtol=0,atol=tolerance):
        raise ValueError('Interface map does not reproduce reference coordinates.')
    return operator


def pressure_forces(packet):
    x,t,normal,area = _patch(packet['points_m'],packet['triangles'])
    p = np.asarray(packet['absolute_pressure_pa'],float)-packet['reference_pressure_pa']
    if p.shape != (len(x),) or not np.isfinite(p).all():
        raise ValueError('Invalid pressure samples.')
    loads = np.zeros_like(x)
    for tri in t:
        a,b,c = x[tri]; vector = np.cross(b-a,c-a)/2
        # Exact consistent linear triangle loads for a linearly varying pressure.
        local = -(p[tri]+p[tri].sum())[:,None]*vector[None,:]/12
        np.add.at(loads,tri,local)
    return loads


def map_pressure(packet, case, region, *, mapping_options=None, checkpoint=lambda: None):
    """Pure preview. Existing force/surface loads are rejected to prevent double loading."""
    if mapping_options is not None:
        if isinstance(mapping_options, dict) and mapping_options.get('method') == 'shared-quadratic':
            from .shared_surface_transfer import map_shared_pressure
            return map_shared_pressure(packet, case, region, mapping_options, checkpoint=checkpoint)
        from .curved_transfer import map_curved_pressure
        return map_curved_pressure(packet, case, region, mapping_options, checkpoint=checkpoint)
    case = SolidCase.model_validate(case.model_dump(mode='json'))
    if case.forces or case.surface_loads:
        raise ValueError('Choose an unloaded structural case; preserve existing loads in a separate load case.')
    if packet.get('format') != 'whisper-pressure-surface' or packet.get('schema_version') != 1 or packet.get('units') != 'SI' or packet.get('normal_convention') != 'solid_outward':
        raise ValueError('Unsupported pressure packet contract.')
    h = build_operator(packet['points_m'],packet['triangles'],case.mesh,region,checkpoint=checkpoint)
    fluid = pressure_forces(packet); forces = np.asarray(h.T@fluid)
    x = np.asarray(packet['points_m']); y = np.asarray(case.mesh.nodes)
    source_force=fluid.sum(axis=0); target_force=forces.sum(axis=0)
    source_moment=np.cross(x,fluid).sum(axis=0); target_moment=np.cross(y,forces).sum(axis=0)
    force_scale=max(float(np.linalg.norm(fluid,axis=1).sum()),1e-12)
    moment_scale=force_scale*max(float(np.linalg.norm(x,axis=1).max()),1e-6)
    if np.linalg.norm(source_force-target_force)>1e-10*force_scale or np.linalg.norm(source_moment-target_moment)>1e-10*moment_scale:
        raise ValueError('Conservative transfer failed force or moment balance.')
    data=case.model_dump(mode='json')
    data['forces']=[SolidForce(node=i,force_n=tuple(row)).model_dump(mode='json') for i,row in enumerate(forces) if np.any(row)]
    mapped=SolidCase.model_validate(data)
    audit=dict(format='anvil-one-way-pressure',schema_version=1,pressure_sha256=_digest(packet),
        source_case_sha256=_digest(case.model_dump(mode='json')),mapped_case_sha256=_digest(data),
        region=region,source_force_n=source_force.tolist(),target_force_n=target_force.tolist(),
        source_moment_nm=source_moment.tolist(),target_moment_nm=target_moment.tolist(),
        loaded_nodes=len(mapped.forces),operator='C3D10 displacement H; nodal force H.T',
        scope='coincident convex planar patch; pressure only; linear static solid')
    return mapped,audit


def run_one_way(bundle, case, region, output, *, executable=None, timeout_s=120, cancel_event=None, mapping_options=None, expected_pressure_sha256=None, expected_case_sha256=None):
    from whisper.pressure_exchange import inspect_pressure, export_pressure
    from whisper.models import ConvergenceCriteria
    from .calculix import solve_solid
    from .mystran_native import NativeCheckError
    from whisper.service import write_json
    def checkpoint():
        if cancel_event is not None and cancel_event.is_set(): raise InterruptedError('One-way coupling canceled.')
    checkpoint()
    case=SolidCase.model_validate(case.model_dump(mode='json'))
    if expected_case_sha256 is not None and _digest(case.model_dump(mode='json')) != expected_case_sha256:
        raise ValueError('Structural case changed since pressure preview.')
    packet=inspect_pressure(bundle,checkpoint=checkpoint)
    if expected_pressure_sha256 is not None and _digest(packet) != expected_pressure_sha256:
        raise ValueError('Pressure source changed since preview.')
    mapped,audit=map_pressure(packet,case,region,mapping_options=mapping_options,checkpoint=checkpoint)
    checkpoint()
    # Freeze the reviewed CFD evidence before a potentially long native solve.
    with tempfile.TemporaryDirectory(prefix='anvil-pressure-') as temporary:
        captured=Path(temporary)/'cfd'
        export_pressure(Path(bundle)/'source',captured,marker=packet['marker'],
            reference_pressure_pa=packet['reference_pressure_pa'],
            criteria=ConvergenceCriteria.model_validate(packet['criteria']),
            allow_initially_converged=packet['allow_initially_converged'],checkpoint=checkpoint)
        if inspect_pressure(captured,checkpoint=checkpoint) != packet: raise ValueError('CFD source changed during capture.')
        checkpoint()
        Path(output).mkdir(parents=True,exist_ok=True)
        folder=Path(tempfile.mkdtemp(prefix='one-way-',dir=Path(output).resolve()))
        # Preserve the reviewed inputs before launch, including on solver failure.
        shutil.copytree(captured,folder/'cfd')
        (folder/'pressure.json').write_bytes(_canonical(packet))
        (folder/'unloaded-case.json').write_bytes(_canonical(case.model_dump(mode='json')))
        audit['native_result_passed']=False
        write_json(folder/'transfer.json',audit)
        state=dict(format='anvil-one-way-run',schema_version=1,status='running',passed=False)
        write_json(folder/'coupling-run.json',state)
        try:
            checkpoint()
            native=solve_solid(mapped,folder,executable=executable,timeout_s=timeout_s,cancel_event=cancel_event)
            native.rename(folder/'solid')
            checkpoint()
            audit['native_result_passed']=True
            write_json(folder/'transfer.json',audit)
            read_one_way_run(folder,_check_state=False,checkpoint=checkpoint)
            state.update(status='verified',passed=True)
        except BaseException as exc:
            canceled=isinstance(exc,(KeyboardInterrupt,InterruptedError)) or (cancel_event is not None and cancel_event.is_set())
            state.update(status='canceled' if canceled else 'failed',error=str(exc),passed=False)
            if isinstance(exc,(KeyboardInterrupt,SystemExit)):raise
            raise NativeCheckError(str(exc),folder) from exc
        finally:
            write_json(folder/'coupling-run.json',state)
    return folder


def read_one_way_run(directory, *, _check_state=True, checkpoint=lambda: None):
    from whisper.pressure_exchange import inspect_pressure
    from .solid_archives import read_solid_run
    from whisper.captured_project_setup import _read,_no_link_path
    checkpoint()
    root=Path(directory);_no_link_path(root)
    # Earlier review archives did not have an explicit lifecycle record. Their
    # native solve and complete transfer must still independently replay below.
    if _check_state and (root/'coupling-run.json').exists():
        state=json.loads(_read(root/'coupling-run.json',64*1024))
        if state.get('format')!='anvil-one-way-run' or state.get('status')!='verified' or state.get('passed') is not True:
            raise ValueError('One-way run did not complete successfully.')
    loaded=read_solid_run(root/'solid',checkpoint=checkpoint)
    checkpoint()
    packet=inspect_pressure(root/'cfd',checkpoint=checkpoint)
    case=SolidCase.model_validate_json(_read(root/'unloaded-case.json',16*1024**2))
    audit=json.loads(_read(root/'transfer.json',1024*1024))
    mapped,replayed=map_pressure(packet,case,audit['region'],mapping_options=audit.get('mapping_options'),checkpoint=checkpoint)
    replayed['native_result_passed']=bool(loaded['result']['passed'])
    if audit != replayed or mapped != loaded['case'] or json.loads(_read(root/'pressure.json',64*1024**2)) != packet:
        raise ValueError('One-way archive does not replay from its retained CFD and FEA evidence.')
    loaded.update(coupling_directory=root,transfer=audit,pressure=packet)
    checkpoint()
    return loaded


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle',type=Path,nargs='?'); parser.add_argument('case',type=Path,nargs='?')
    parser.add_argument('--region'); parser.add_argument('--output',type=Path)
    parser.add_argument('--inspect',type=Path,help='Replay an existing combined archive without launching a solver')
    parser.add_argument('--calculix'); parser.add_argument('--timeout',type=float,default=120)
    parser.add_argument('--surface-options',type=Path,help='Explicit curved-surface projection/coverage tolerances JSON')
    parser.add_argument('--preview',action='store_true',help='Print force/moment audit without solving or changing files')
    args=parser.parse_args()
    if args.inspect:
        if args.bundle or args.case or args.region or args.output or args.preview or args.calculix or args.surface_options:
            parser.error('--inspect cannot be combined with solve/preview arguments')
        loaded=read_one_way_run(args.inspect)
        print(json.dumps(loaded['transfer'],indent=2));return
    if not args.bundle or not args.case or not args.region or (not args.preview and not args.output):
        parser.error('Provide bundle, case, --region and (for solving) --output')
    case=SolidCase.model_validate_json(args.case.read_text())
    options=json.loads(args.surface_options.read_text()) if args.surface_options else None
    if args.preview:
        from whisper.pressure_exchange import inspect_pressure
        _,audit=map_pressure(inspect_pressure(args.bundle),case,args.region,mapping_options=options); print(json.dumps(audit,indent=2))
    else:
        print(run_one_way(args.bundle,case,args.region,args.output,executable=args.calculix,timeout_s=args.timeout,mapping_options=options))


if __name__ == '__main__': main()
