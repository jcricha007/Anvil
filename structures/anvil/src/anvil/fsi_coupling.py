"""Experimental quasi-static preCICE/SU2/CalculiX pair, separate from one-way release.

One equilibrium window, pressure-only Euler, small displacement and a clamped
planar reference interface. Native validation covers the clamped-patch integration
benchmark, not transient or flutter prediction. Preparation is portable; paired
execution requires Linux.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time
from typing import Literal
import numpy as np
from pydantic import Field,FiniteFloat,StrictInt
from .models import Record
from .solids import SolidCase
from .cfd_transfer import build_operator,map_pressure,_canonical


class FSISettings(Record):
    schema_version: Literal[1]=1
    region: str=Field(min_length=1,max_length=80)
    max_iterations: StrictInt=Field(default=30,ge=3,le=50)
    relative_tolerance: FiniteFloat=Field(default=1e-5,gt=0,le=1e-3)
    displacement_absolute_m: FiniteFloat=Field(default=1e-9,gt=0,le=1e-6)
    force_absolute_n: FiniteFloat=Field(default=1e-6,gt=0,le=.01)
    relaxation: FiniteFloat=Field(default=.5,gt=0,le=1)
    max_displacement_fraction: FiniteFloat=Field(default=.001,gt=0,le=.01)
    solver_timeout_s: FiniteFloat=Field(default=120,gt=0,le=600)
    total_timeout_s: FiniteFloat=Field(default=1800,gt=0,le=7200)
    output_limit_mib: StrictInt=Field(default=1024,ge=128,le=2048)


def configuration(settings):
    s=FSISettings.model_validate(settings)
    return f'''<?xml version="1.0" encoding="UTF-8"?>
<precice-configuration>
  <data:vector name="Force"/><data:vector name="Displacement"/>
  <mesh name="Fluid-Mesh" dimensions="3"><use-data name="Force"/><use-data name="Displacement"/></mesh>
  <mesh name="Solid-Mesh" dimensions="3"><use-data name="Force"/><use-data name="Displacement"/></mesh>
  <participant name="Fluid">
    <provide-mesh name="Fluid-Mesh"/><receive-mesh name="Solid-Mesh" from="Solid"/>
    <write-data name="Force" mesh="Fluid-Mesh"/><read-data name="Displacement" mesh="Fluid-Mesh"/>
    <mapping:nearest-neighbor direction="write" from="Fluid-Mesh" to="Solid-Mesh" constraint="conservative"/>
    <mapping:nearest-neighbor direction="read" from="Solid-Mesh" to="Fluid-Mesh" constraint="consistent"/>
  </participant>
  <participant name="Solid">
    <provide-mesh name="Solid-Mesh"/>
    <read-data name="Force" mesh="Solid-Mesh"/><write-data name="Displacement" mesh="Solid-Mesh"/>
  </participant>
  <m2n:sockets acceptor="Fluid" connector="Solid" exchange-directory="exchange"/>
  <coupling-scheme:serial-implicit>
    <participants first="Fluid" second="Solid"/>
    <time-window-size value="1"/><max-time value="1"/><max-iterations value="{s.max_iterations}"/>
    <relative-convergence-measure data="Displacement" mesh="Solid-Mesh" limit="{s.relative_tolerance:.17g}"/>
    <relative-convergence-measure data="Force" mesh="Solid-Mesh" limit="{s.relative_tolerance:.17g}"/>
    <exchange data="Force" mesh="Solid-Mesh" from="Fluid" to="Solid" initialize="true"/>
    <exchange data="Displacement" mesh="Solid-Mesh" from="Solid" to="Fluid" initialize="true"/>
    <acceleration:constant>
      <relaxation value="{s.relaxation:.17g}"/>
    </acceleration:constant>
  </coupling-scheme:serial-implicit>
</precice-configuration>
'''


def _write(path,value):
    path=Path(path);temporary=path.with_name(path.name+'.tmp')
    temporary.write_bytes(_canonical(value));temporary.replace(path)


def _json(path):
    from whisper.pressure_exchange import _read
    return json.loads(_read(Path(path),32*1024**2))


def prepare_fsi(bundle,case,recipe,settings,output,*,su2_cfd,su2_def,calculix):
    from whisper.pressure_exchange import inspect_pressure,export_pressure,read_surface
    from whisper.models import ConvergenceCriteria,RunManifest
    from whisper.preparation import ExternalFlowRecipe,configuration as flow_configuration
    from .fsi_native import tetra_mesh
    s=FSISettings.model_validate(settings).model_copy(deep=True);case=SolidCase.model_validate(case).model_copy(deep=True)
    recipe=ExternalFlowRecipe.model_validate(recipe).model_copy(deep=True);packet=inspect_pressure(bundle)
    map_pressure(packet,case,s.region)
    source=Path(bundle)/'source';reference=(source/'inputs/mesh.su2').read_bytes()
    tetra_mesh(reference)
    manifest=RunManifest.model_validate_json((source/'manifest.json').read_text())
    text,_=flow_configuration(manifest.case,source/'inputs/mesh.su2',recipe)
    if text != (source/'inputs/case.cfg').read_text():
        raise ValueError('Explicit CFD recipe does not reproduce the baseline configuration.')
    h=build_operator(packet['points_m'],packet['triangles'],case.mesh,s.region)
    vertices=np.asarray(case.mesh.nodes)[case.mesh.region_nodes(s.region)]
    if len(np.unique(vertices,axis=0))!=len(vertices):
        raise ValueError('preCICE interface coordinates must be unique.')
    # Other CFD markers stay fixed. Their shared interface perimeter must be
    # restrained in every structural translation, including quadratic midnodes.
    fixed=set();marker=packet['marker']
    for other in re.findall(r'^\s*MARKER_TAG\s*=\s*(\S+)\s*$',reference.decode(),re.M):
        if other!=marker:fixed.update(read_surface(reference,other)[0])
    restrained={i:set() for i in range(len(case.mesh.nodes))}
    for support in case.supports:restrained[support.node].update(support.dofs)
    # CFD corners alone do not constrain quadratic solid edge midnodes. Check
    # the entire structural perimeter even when the fluid boundary is coarse.
    from .solids import FACES
    edges={}
    for element,face in case.mesh.face_regions[s.region]:
        nodes=[case.mesh.tetrahedra[element][i] for i in FACES[face-1]]
        for a,b,mid in ((0,1,3),(1,2,4),(2,0,5)):
            edges.setdefault(tuple(sorted((nodes[a],nodes[b]))),[]).append(nodes[mid])
    perimeter={node for edge,mids in edges.items() if len(mids)==1 for node in (*edge,*mids)}
    if any(restrained[node]!={1,2,3} for node in perimeter):
        raise ValueError('The entire structural interface perimeter, including quadratic midnodes, must be clamped.')
    for i,node in enumerate(packet['global_point_ids']):
        if node in fixed and any(restrained[int(n)]!={1,2,3} for n,w in zip(h[i].indices,h[i].data) if abs(w)>1e-12):
            raise ValueError('Shared CFD perimeter must have all structural displacement components clamped.')
    root=Path(output).resolve();root.mkdir(parents=True,exist_ok=False)
    export_pressure(source,root/'cfd',marker=marker,reference_pressure_pa=packet['reference_pressure_pa'],
        criteria=ConvergenceCriteria.model_validate(packet['criteria']),allow_initially_converged=packet['allow_initially_converged'])
    if inspect_pressure(root/'cfd')!=packet:raise ValueError('Baseline changed while preparing the pair.')
    _write(root/'solid-case.json',case.model_dump(mode='json'));_write(root/'recipe.json',recipe.model_dump(mode='json'))
    _write(root/'settings.json',s.model_dump(mode='json'))
    _write(root/'executables.json',dict(su2_cfd=str(su2_cfd),su2_def=str(su2_def),calculix=str(calculix)))
    (root/'precice-config.xml').write_text(configuration(s))
    _write(root/'preparation.json',dict(format='anvil-fsi-preparation',schema_version=1,
        qualification='experimental_clamped_patch_scope',
        files={name:hashlib.sha256((root/name).read_bytes()).hexdigest() for name in
               ('solid-case.json','recipe.json','settings.json','executables.json','precice-config.xml','cfd/pressure.json')}))
    return root


def verify_preparation(root):
    from whisper.pressure_exchange import inspect_pressure
    from whisper.pressure_exchange import _read
    root=Path(root)
    if root.is_symlink():raise ValueError('Linked FSI preparation.')
    record=_json(root/'preparation.json')
    expected={'solid-case.json','recipe.json','settings.json','executables.json','precice-config.xml','cfd/pressure.json'}
    if record.get('format')!='anvil-fsi-preparation' or record.get('schema_version')!=1 or set(record.get('files',{}))!=expected:
        raise ValueError('Invalid FSI preparation inventory.')
    for name,sha in record['files'].items():
        p=root/name
        if p.is_symlink() or hashlib.sha256(_read(p,32*1024**2)).hexdigest()!=sha:raise ValueError('FSI preparation changed: '+name)
    inspect_pressure(root/'cfd')
    s=FSISettings.model_validate(_json(root/'settings.json'))
    if (root/'precice-config.xml').read_text()!=configuration(s):raise ValueError('FSI configuration does not replay.')
    return s


def read_fsi_run(directory):
    """Solver-free replay of the accepted window and its native evidence."""
    return _read_fsi_evidence(directory)[0]


def _read_fsi_evidence(directory):
    """Return status and the exact common-baseline inputs used by replay."""
    from .fsi_native import scan_budget
    root=Path(directory);s=verify_preparation(root)
    scan_budget(root,s.output_limit_mib*1024**2,20000)
    report=_json(root/'run.json')
    if (report.get('format')!='anvil-fsi-run' or report.get('schema_version')!=1
            or report.get('passed') is not True or report.get('status')!='equilibrium_checks_passed'):
        raise ValueError('FSI run has no verified equilibrium.')
    fluid=_json(root/'Fluid/result.json');solid=_json(root/'Solid/result.json')
    for row in (fluid,solid):
        if row.get('finalized') is not True or len(row.get('accepted',[]))!=1:
            raise ValueError('Both participants must finalize exactly one equilibrium window.')
        if row['accepted'][0].get('accepted') is not True:
            raise ValueError('Participant result is not an accepted window.')
    check=equilibrium_check(fluid['accepted'][0],solid['accepted'][0],s)
    if not check['passed'] or check!=report.get('checks'):
        raise ValueError('Archived interface equilibrium does not replay.')
    evidence=verify_final_solvers(root,fluid['accepted'][0],solid['accepted'][0],s)
    return report,evidence


def equilibrium_check(fluid,solid,settings):
    s=FSISettings.model_validate(settings)
    uf=np.asarray(fluid['incoming'],float);us=np.asarray(solid['outgoing'],float)
    ff=np.asarray(fluid['outgoing'],float);fs=np.asarray(solid['incoming'],float)
    if uf.shape!=us.shape or ff.shape!=fs.shape or uf.shape!=ff.shape or uf.ndim!=2 or uf.shape[1]!=3 or not len(uf) or not all(np.isfinite(v).all() for v in (uf,us,ff,fs)):
        raise ValueError('Invalid final participant fields.')
    displacement=float(np.linalg.norm(uf-us));force=float(np.linalg.norm(ff-fs))
    du=s.displacement_absolute_m+s.relative_tolerance*max(float(np.linalg.norm(us)),float(np.linalg.norm(uf)))
    df=s.force_absolute_n+s.relative_tolerance*max(float(np.linalg.norm(fs)),float(np.linalg.norm(ff)))
    if not np.isfinite([displacement,force,du,df]).all():raise ValueError('Nonfinite interface equilibrium norm.')
    return dict(passed=displacement<=du and force<=df,displacement_mismatch_m=displacement,
                force_mismatch_n=force,displacement_limit_m=du,force_limit_n=df)


def verify_final_solvers(root,fluid,solid,settings):
    """Recompute accepted fields from the retained native CFD/FEA solves."""
    from whisper.pressure_exchange import inspect_pressure,pressure_from_run
    from whisper.models import ConvergenceCriteria
    from whisper.models import RunManifest
    from whisper.preparation import ExternalFlowRecipe,configuration as flow_configuration
    from .fsi_native import verify_deformation
    from .fsi_participant import moving_pressure_forces
    from .solid_archives import read_solid_run
    from .solids import SolidForce
    root=Path(root);s=FSISettings.model_validate(settings)
    for row in (fluid,solid):
        if type(row.get('iteration')) is not int or not 1<=row['iteration']<=s.max_iterations:
            raise ValueError('Invalid accepted iteration.')
    fd=root/'Fluid'/f"iteration-{fluid['iteration']:04d}"
    sd=root/'Solid'/f"iteration-{solid['iteration']:04d}"
    packet=inspect_pressure(root/'cfd');case=SolidCase.model_validate_json((root/'solid-case.json').read_text())
    nodes=case.mesh.region_nodes(s.region)
    h=build_operator(packet['points_m'],packet['triangles'],case.mesh,s.region)[:,nodes]
    target=np.asarray(packet['points_m'])+h@np.asarray(fluid['incoming'])
    current=pressure_from_run(fd/'cfd',packet['marker'],packet['reference_pressure_pa'],
        ConvergenceCriteria.model_validate(packet['criteria']),allow_initially_converged=packet['allow_initially_converged'])
    baseline=RunManifest.model_validate_json((root/'cfd/source/manifest.json').read_text())
    native=RunManifest.model_validate_json((fd/'cfd/manifest.json').read_text())
    expected_case=baseline.case.model_copy(deep=True)
    expected_case.geometry.uri='native/mesh.su2'
    expected_case.geometry.sha256=hashlib.sha256((fd/'cfd/inputs/mesh.su2').read_bytes()).hexdigest()
    if native.case!=expected_case:raise ValueError('Accepted CFD changed flow conditions or the canonical case.')
    text,_=flow_configuration(native.case,fd/'cfd/inputs/mesh.su2',ExternalFlowRecipe.model_validate_json((root/'recipe.json').read_text()))
    if text!=(fd/'cfd/inputs/case.cfg').read_text():raise ValueError('Accepted CFD changed the prescribed physics or numerics.')
    verify_deformation((root/'cfd/source/inputs/mesh.su2').read_bytes(),
        (fd/'cfd/inputs/mesh.su2').read_bytes(),packet['marker'],target)
    expected_force=np.asarray(h.T@moving_pressure_forces(current,packet))
    if not np.allclose(expected_force,fluid['outgoing'],rtol=1e-12,atol=1e-12):raise ValueError('Accepted CFD load does not replay.')
    loaded=read_solid_run(sd/'solid')
    data=case.model_dump(mode='json');data['forces']=[SolidForce(node=n,force_n=tuple(f)).model_dump(mode='json')
        for n,f in zip(nodes,solid['incoming']) if np.any(f)]
    if loaded['case']!=SolidCase.model_validate(data):raise ValueError('Accepted solid differs from its baseline and exchanged forces.')
    if not np.allclose(np.asarray(loaded['result']['displacement_m'])[nodes],solid['outgoing'],rtol=1e-12,atol=1e-14):
        raise ValueError('Accepted structural displacement does not replay.')
    return dict(pressure=packet, unloaded_case=case, region=s.region,
                fluid_iteration=fluid['iteration'], solid_iteration=solid['iteration'])


def run_fsi(directory,*,cancel_event=None):
    """Own both participant process groups through exit; a failed pair stays failed."""
    from .fsi_native import scan_budget
    if not sys.platform.startswith('linux'):raise RuntimeError('The native preCICE pair requires Linux/WSL; Windows preparation and component tests remain available.')
    if cancel_event is not None and cancel_event.is_set():raise InterruptedError('FSI pair canceled before launch.')
    root=Path(directory).resolve();s=verify_preparation(root)
    if (root/'run.json').exists():raise ValueError('A prepared FSI pair is single-use; choose a fresh preparation.')
    executables=_json(root/'executables.json');pins={}
    if set(executables)!={'su2_cfd','su2_def','calculix'}:raise ValueError('Invalid FSI executable inventory.')
    for name,value in executables.items():
        p=Path(value)
        if not p.is_absolute() or not p.is_file() or not os.access(p,os.X_OK):raise ValueError('Select an absolute Linux executable for '+name)
        pins[name]=hashlib.sha256(p.read_bytes()).hexdigest()
    # Atomic single-use claim prevents simultaneous supervisors from owning the
    # same exchange directory and overwriting each other's evidence.
    with (root/'run.lock').open('x') as claim:claim.write(str(os.getpid())+'\n')
    _write(root/'runtime-pins.json',pins)
    (root/'exchange').mkdir();processes=[];streams=[];start=time.monotonic()
    report=dict(format='anvil-fsi-run',schema_version=1,passed=False,status='running',native_pair_qualification='experimental')
    _write(root/'run.json',report)
    try:
        env=dict(os.environ,OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1')
        for name in ('Fluid','Solid'):
            if cancel_event is not None and cancel_event.is_set():raise InterruptedError('FSI pair canceled.')
            out=(root/(name+'.stdout.log')).open('xb');err=(root/(name+'.stderr.log')).open('xb');streams.extend((out,err))
            processes.append(subprocess.Popen([sys.executable,'-m','anvil.fsi_participant',name],cwd=root,
                stdout=out,stderr=err,stdin=subprocess.DEVNULL,env=env,start_new_session=True,shell=False))
        while True:
            scan_budget(root,s.output_limit_mib*1024**2,20000)
            if cancel_event is not None and cancel_event.is_set():raise InterruptedError('FSI pair canceled.')
            if time.monotonic()-start>s.total_timeout_s:raise TimeoutError('FSI pair exceeded the wall-time limit.')
            codes=[p.poll() for p in processes]
            if any(c is not None and c!=0 for c in codes):raise RuntimeError('A participant failed; stopping its peer and all owned solver children.')
            if all(c is not None for c in codes):break
            time.sleep(.05)
        fluid=_json(root/'Fluid/result.json');solid=_json(root/'Solid/result.json')
        if not fluid['finalized'] or not solid['finalized'] or len(fluid['accepted'])!=1 or len(solid['accepted'])!=1:
            raise ValueError('Both participants must finalize exactly one equilibrium window.')
        check=equilibrium_check(fluid['accepted'][0],solid['accepted'][0],s)
        if not check['passed']:raise ValueError('preCICE stopped without independently verified interface equilibrium.')
        verify_final_solvers(root,fluid['accepted'][0],solid['accepted'][0],s)
        for name,value in executables.items():
            if hashlib.sha256(Path(value).read_bytes()).hexdigest()!=pins[name]:raise ValueError('Native runtime changed during coupling.')
        verify_preparation(root)
        report.update(passed=True,status='equilibrium_checks_passed',checks=check,
                      iterations={name:r['iterations'] for name,r in [('Fluid',fluid),('Solid',solid)]})
        return report
    except BaseException as exc:
        report.update(status='canceled' if isinstance(exc,InterruptedError) else 'failed',error=str(exc));raise
    finally:
        # Even an already-exited participant may have descendants in its group.
        for p in processes:
            try:os.killpg(p.pid,signal.SIGKILL)
            except ProcessLookupError:pass
        for p in processes:p.wait()
        for stream in streams:stream.close()
        report['elapsed_seconds']=time.monotonic()-start
        _write(root/'run.json',report)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    commands=parser.add_subparsers(dest='command',required=True)
    prepare=commands.add_parser('prepare');prepare.add_argument('request',type=Path);prepare.add_argument('output',type=Path)
    run=commands.add_parser('run');run.add_argument('directory',type=Path)
    inspect=commands.add_parser('inspect');inspect.add_argument('directory',type=Path)
    args=parser.parse_args()
    if args.command=='run':print(json.dumps(run_fsi(args.directory),indent=2));return
    if args.command=='inspect':print(json.dumps(read_fsi_run(args.directory),indent=2));return
    r=json.loads(args.request.read_text())
    case=SolidCase.model_validate_json(Path(r['solid_case']).read_text())
    recipe=json.loads(Path(r['recipe']).read_text())
    print(prepare_fsi(r['pressure_bundle'],case,recipe,FSISettings.model_validate(r['settings']),args.output,**r['executables']))


if __name__=='__main__':main()
