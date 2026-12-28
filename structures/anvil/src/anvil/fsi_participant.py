"""Real solver participants for the experimental preCICE quasi-static pair."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import re
import sys
import numpy as np


def participant_loop(participant,*,name,vertices,initial,evaluate,max_iterations,record=None):
    """Checkpoint physical state; evaluations restart from immutable solver inputs.

    Evaluation IDs deliberately never rewind: rejected native solves remain as
    diagnostic evidence, while only completed windows enter the accepted state.
    """
    mesh=name+'-Mesh';fluid=name=='Fluid'
    read='Displacement' if fluid else 'Force';write='Force' if fluid else 'Displacement'
    ids=participant.set_mesh_vertices(mesh,vertices)
    if participant.requires_initial_data():participant.write_data(mesh,write,ids,initial)
    participant.initialize()
    incoming=np.zeros_like(initial);outgoing=initial.copy();time=0.;checkpoint=None
    accepted=[];iterations=rollbacks=checkpoints=0
    while participant.is_coupling_ongoing():
        if iterations>=max_iterations:raise RuntimeError('FSI iteration limit exhausted before an accepted window.')
        if participant.requires_writing_checkpoint():
            checkpoint=(time,incoming.copy(),outgoing.copy());checkpoints+=1
        dt=min(1.,participant.get_max_time_step_size())
        incoming=np.asarray(participant.read_data(mesh,read,ids,dt),float)
        if incoming.shape!=initial.shape or not np.isfinite(incoming).all():raise ValueError('Invalid incoming interface field.')
        iterations+=1
        outgoing=np.asarray(evaluate(incoming.copy(),iterations),float)
        if outgoing.shape!=initial.shape or not np.isfinite(outgoing).all():raise ValueError('Invalid outgoing interface field.')
        row=dict(iteration=iterations,incoming=incoming.tolist(),outgoing=outgoing.tolist(),accepted=False)
        participant.write_data(mesh,write,ids,outgoing);participant.advance(dt);time+=dt
        if participant.requires_reading_checkpoint():
            if checkpoint is None:raise RuntimeError('preCICE requested rollback without a checkpoint.')
            time,incoming,outgoing=checkpoint[0],checkpoint[1].copy(),checkpoint[2].copy();rollbacks+=1
        elif participant.is_time_window_complete():
            row['accepted']=True;accepted.append(row)
        if record is not None:record(row)
    participant.finalize()
    return dict(participant=name,iterations=iterations,rollbacks=rollbacks,checkpoints=checkpoints,
                accepted=accepted,finalized=True)


def moving_pressure_forces(packet,reference):
    """Consistent nodal pressure on the current triangular surface, without projection."""
    if packet['global_point_ids']!=reference['global_point_ids'] or packet['triangles']!=reference['triangles']:
        raise ValueError('Moving interface changed topology.')
    x=np.asarray(packet['points_m']);base=np.asarray(reference['points_m']);t=np.asarray(packet['triangles'])
    p=np.asarray(packet['absolute_pressure_pa'])-packet['reference_pressure_pa']
    if not np.isfinite(x).all() or not np.isfinite(p).all():raise ValueError('Nonfinite moving pressure field.')
    force=np.zeros_like(x,dtype=float)
    for tri in t:
        a,b,c=x[tri];vector=np.cross(b-a,c-a)/2
        a,b,c=base[tri];original=np.cross(b-a,c-a)/2
        if np.dot(vector,original)<=0:raise ValueError('Moving interface reversed its normal.')
        np.add.at(force,tri,-(p[tri]+p[tri].sum())[:,None]*vector[None,:]/12)
    return force


def main(name):
    from .fsi_coupling import verify_preparation,_write
    from .coupling_participant import runtime
    from .fsi_native import deform_surface,serial_process
    from .cfd_transfer import build_operator,pressure_forces
    from .solids import SolidCase,SolidForce
    from whisper.pressure_exchange import inspect_pressure,pressure_from_run
    from whisper.models import ConvergenceCriteria,RunManifest
    from whisper.preparation import ExternalFlowRecipe,prepare_3d
    from whisper.adapters.su2 import execute_su2
    import precice
    if name not in {'Fluid','Solid'}:raise ValueError('Unknown FSI participant.')
    root=Path.cwd();settings=verify_preparation(root);identity=runtime()
    if not identity['socket_transport_ready']:raise RuntimeError('preCICE socket transport unavailable.')
    packet=inspect_pressure(root/'cfd')
    case=SolidCase.model_validate_json((root/'solid-case.json').read_text())
    recipe=ExternalFlowRecipe.model_validate_json((root/'recipe.json').read_text())
    criteria=ConvergenceCriteria.model_validate(packet['criteria'])
    executables=json.loads((root/'executables.json').read_text());pins=json.loads((root/'runtime-pins.json').read_text())
    def runtime_pins():
        for key,value in executables.items():
            if hashlib.sha256(Path(value).read_bytes()).hexdigest()!=pins[key]:raise ValueError('Pinned native runtime changed: '+key)
    nodes=case.mesh.region_nodes(settings.region);vertices=np.asarray(case.mesh.nodes)[nodes]
    h=build_operator(packet['points_m'],packet['triangles'],case.mesh,settings.region)[:,nodes]
    maximum=settings.max_displacement_fraction*np.ptp(vertices,axis=0).max()
    reference=(root/'cfd/source/inputs/mesh.su2').read_bytes()
    config=(root/'cfd/source/inputs/case.cfg').read_text()
    manifest=RunManifest.model_validate_json((root/'cfd/source/manifest.json').read_text())
    work=root/name;work.mkdir(exist_ok=False)
    def evaluate(incoming,iteration):
        runtime_pins();directory=work/f'iteration-{iteration:04d}';directory.mkdir()
        if name=='Fluid':
            if np.linalg.norm(incoming,axis=1).max()>maximum:raise ValueError('Requested displacement exceeds the small-deformation limit.')
            motion=np.asarray(h@incoming)
            deformed,checks=deform_surface(reference,config,packet,motion,directory/'deformation',executables['su2_def'],settings.solver_timeout_s)
            _write(directory/'mesh-checks.json',checks)
            (directory/'mesh.su2').write_bytes(deformed)
            flow=manifest.case.model_copy(deep=True);flow.geometry.uri='mesh.su2'
            flow.geometry.sha256=hashlib.sha256(deformed).hexdigest()
            _write(directory/'case.json',flow.model_dump(mode='json'))
            prepared=prepare_3d(directory/'case.json',recipe,directory/'prepared')
            execute_su2(case_path=prepared/'case.json',native_case=prepared/'native',config='case.cfg',
                output_directory=directory/'cfd',executable=executables['su2_cfd'],timeout_seconds=settings.solver_timeout_s,
                process_runner=serial_process)
            if not re.search(r'\b8\.5\.0\b',(directory/'cfd/stdout.log').read_text(errors='replace')):
                raise ValueError('Native SU2_CFD 8.5.0 required.')
            current=pressure_from_run(directory/'cfd',packet['marker'],packet['reference_pressure_pa'],criteria,
                allow_initially_converged=packet['allow_initially_converged'])
            if not np.allclose(current['points_m'],np.asarray(packet['points_m'])+motion,rtol=0,atol=1e-9):raise ValueError('CFD solve did not use requested interface motion.')
            force=moving_pressure_forces(current,packet);outgoing=np.asarray(h.T@force)
            # Check force and current-coordinate moment; H maps current position too.
            f=np.linalg.norm(force.sum(axis=0)-outgoing.sum(axis=0))
            m=np.linalg.norm(np.cross(np.asarray(current['points_m']),force).sum(axis=0)-np.cross(vertices+incoming,outgoing).sum(axis=0))
            scale=max(float(np.linalg.norm(force,axis=1).sum()),1e-12)
            if f>1e-9*scale or m>1e-9*scale*max(float(np.linalg.norm(vertices+incoming,axis=1).max()),1e-6):
                raise ValueError('Moving load transfer failed force/moment conservation.')
            _write(directory/'pressure.json',current)
        else:
            from .calculix import solve_solid
            from .solid_archives import read_solid_run
            data=case.model_dump(mode='json')
            data['forces']=[SolidForce(node=n,force_n=tuple(f)).model_dump(mode='json') for n,f in zip(nodes,incoming) if np.any(f)]
            loaded=SolidCase.model_validate(data)
            solved=solve_solid(loaded,directory,executable=executables['calculix'],timeout_s=settings.solver_timeout_s)
            solved.rename(directory/'solid');result=read_solid_run(directory/'solid')
            outgoing=np.asarray(result['result']['displacement_m'])[nodes]
            if np.linalg.norm(outgoing,axis=1).max()>maximum:raise ValueError('Calculated displacement exceeds the small-deformation limit.')
        runtime_pins();return outgoing
    initial=np.asarray(h.T@pressure_forces(packet)) if name=='Fluid' else np.zeros_like(vertices)
    participant=precice.Participant(name,str(root/'precice-config.xml'),0,1)
    result=participant_loop(participant,name=name,vertices=vertices,initial=initial,evaluate=evaluate,
        max_iterations=settings.max_iterations,record=lambda row:_write(work/f"iteration-{row['iteration']:04d}"/'exchange.json',row))
    result['runtime']=identity;_write(work/'result.json',result)


if __name__=='__main__':main(sys.argv[1])
