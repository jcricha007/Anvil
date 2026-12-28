"""Bounded serial solver children and reference-based SU2 mesh deformation."""
from __future__ import annotations
import hashlib
import math
import os
from pathlib import Path
import re
import subprocess
import time
import numpy as np


def scan_budget(root, limit=128*1024**2, entries=512):
    total=0; count=0
    for p in Path(root).rglob('*'):
        count+=1
        if p.is_symlink():raise ValueError('Linked FSI artifact.')
        if p.is_file():
            try:size=p.stat().st_size
            except FileNotFoundError:continue  # Solvers remove temporary files while running.
            total+=size
            if size>32*1024**2:raise ValueError('FSI artifact exceeds 32 MiB.')
        if count>entries or total>limit:raise ValueError('FSI output budget exceeded.')


def serial_process(*,command,working_directory,stdout_path,stderr_path,timeout_seconds,cancel=None):
    """POSIX child inherits the participant's owned process group, including probes.

    No shell, MPI launcher, detached session or background helper. The parent
    supervisor kills that entire group on failure, cancellation or deadline.
    """
    from whisper.execution import ProcessOutcome
    from whisper.models import ExecutionStatus
    if os.name=='nt':raise RuntimeError('FSI serial process groups require Linux.')
    if not math.isfinite(timeout_seconds) or not 0<timeout_seconds<=600:raise ValueError('Invalid solver timeout.')
    start=time.monotonic();status=ExecutionStatus.FAILED;timed_out=False
    process=None
    env=dict(os.environ,OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1')
    with Path(stdout_path).open('xb') as out,Path(stderr_path).open('xb') as err:
        try:
            process=subprocess.Popen(command,cwd=working_directory,stdout=out,stderr=err,
                stdin=subprocess.DEVNULL,env=env,shell=False)
            while True:
                scan_budget(Path(stdout_path).parent)
                if cancel is not None and cancel.is_set():status=ExecutionStatus.CANCELLED;break
                if time.monotonic()-start>=timeout_seconds:status=ExecutionStatus.TIMED_OUT;timed_out=True;break
                code=process.poll()
                if code is not None:
                    status=ExecutionStatus.COMPLETED if code==0 else ExecutionStatus.FAILED;break
                time.sleep(.05)
        finally:
            if process is not None:
                if process.poll() is None:process.kill()
                process.wait()
    return ProcessOutcome(status,process.returncode,time.monotonic()-start,timed_out)


def tetra_mesh(raw):
    """Read the volume prefix; full boundary validation is done by read_surface."""
    lines=iter(line.split('%')[0].strip() for line in raw.decode('utf-8-sig').splitlines() if line.split('%')[0].strip())
    def count(key):
        name,value=next(lines).split('=',1)
        if name.strip()!=key:raise ValueError('Expected '+key)
        return int(value.strip())
    if count('NDIME')!=3:raise ValueError('3D tetrahedral CFD mesh required.')
    n=count('NELEM')
    if not 1<=n<=200000:raise ValueError('CFD cell budget exceeded.')
    cells=[]
    for _ in range(n):
        row=list(map(int,next(lines).split()))
        if row[0]!=10 or len(row) not in (5,6):raise ValueError('Two-way coupling currently requires linear CFD tetrahedra.')
        cells.append(row[1:5])
    n=count('NPOIN')
    if not 4<=n<=100000:raise ValueError('CFD point budget exceeded.')
    points=[]
    for i in range(n):
        row=next(lines).split()
        if len(row) not in (3,4) or (len(row)==4 and int(row[3])!=i):raise ValueError('Sequential CFD point IDs required.')
        points.append(list(map(float,row[:3])))
    x=np.asarray(points);t=np.asarray(cells)
    if t.min()<0 or t.max()>=n or not np.isfinite(x).all():raise ValueError('Invalid CFD mesh.')
    d=np.linalg.det(np.stack((x[t[:,1]]-x[t[:,0]],x[t[:,2]]-x[t[:,0]],x[t[:,3]]-x[t[:,0]]),axis=2))
    if not np.isfinite(d).all() or np.any(np.abs(d)<=1e-16):raise ValueError('Degenerate or nonfinite CFD tetrahedron.')
    return x,t,d


def verify_deformation(reference,deformed,marker,expected_points):
    from whisper.pressure_exchange import read_surface
    x,t,d=tetra_mesh(reference);y,s,e=tetra_mesh(deformed)
    if not np.array_equal(t,s) or len(x)!=len(y):raise ValueError('Mesh deformation changed volume topology.')
    ratio=e/d
    if not np.isfinite(ratio).all() or np.any(ratio<=.1):raise ValueError('Mesh deformation inverted/collapsed a cell or retained less than 10% of its volume.')
    ids,points,tri=read_surface(reference,marker);new_ids,new_points,new_tri=read_surface(deformed,marker)
    if ids!=new_ids or tri!=new_tri:
        raise ValueError('Mesh deformation changed topology or interface identity.')
    if not np.allclose(new_points,expected_points,rtol=0,atol=1e-9):raise ValueError('Deformed wall does not reproduce requested absolute positions.')
    # Every other boundary must remain fixed, including the common perimeter.
    pattern=r'^\s*MARKER_TAG\s*=\s*(\S+)\s*$'
    markers=re.findall(pattern,reference.decode(),re.M)
    changed_markers=re.findall(pattern,deformed.decode(),re.M)
    if len(set(markers))!=len(markers) or sorted(markers)!=sorted(changed_markers):
        raise ValueError('Mesh deformation changed boundary markers.')
    for other in markers:
        if other==marker:continue
        fixed,_,faces=read_surface(reference,other)
        changed,_,changed_faces=read_surface(deformed,other)
        if fixed!=changed or faces!=changed_faces:raise ValueError('Mesh deformation changed fixed boundary topology.')
        if not np.allclose(y[fixed],x[fixed],rtol=0,atol=1e-9):raise ValueError('A fixed CFD boundary moved.')
    return dict(minimum_volume_ratio=float(ratio.min()),maximum_wall_position_error_m=float(np.max(np.abs(new_points-expected_points))))


def deform_surface(reference,config,packet,displacement,output,executable,timeout_s=120):
    """Always deform the reference mesh to absolute positions; never accumulate motion."""
    from whisper.workbench.cfd_run import update_config
    from whisper.pressure_exchange import read_surface
    root=Path(output).resolve();root.mkdir(parents=True,exist_ok=False)
    ids,x,tri=read_surface(reference,packet['marker'])
    u=np.asarray(displacement,float)
    if u.shape!=x.shape or not np.isfinite(u).all():raise ValueError('Invalid interface displacement.')
    target=x+u
    if not np.isfinite(target).all():raise ValueError('Nonfinite absolute interface positions.')
    (root/'mesh.su2').write_bytes(reference)
    # SU2 SURFACE_FILE stores global ID followed by the NEW absolute coordinates.
    (root/'surface_positions.dat').write_text('\n'.join(str(i)+' '+ ' '.join(f'{v:.17g}' for v in p) for i,p in zip(ids,target))+'\n')
    text=update_config(config,dict(DV_KIND='SURFACE_FILE',DV_MARKER=f"( {packet['marker']} )",DV_PARAM='( 1 )',DV_VALUE='1',
        DV_FILENAME='surface_positions.dat',MESH_OUT_FILENAME='deformed.su2',REORIENT_ELEMENTS='NO',
        DEFORM_LINEAR_SOLVER='FGMRES',DEFORM_LINEAR_SOLVER_ITER='1000',DEFORM_LINEAR_SOLVER_ERROR='1e-12',
        DEFORM_NONLINEAR_ITER='1',DEFORM_STIFFNESS_TYPE='INVERSE_VOLUME'))
    (root/'case.cfg').write_text(text)
    binary=Path(executable)
    before=hashlib.sha256(binary.read_bytes()).hexdigest()
    if os.name=='nt':
        # Component qualification only. The preCICE pair remains Linux-only.
        from oxcart_owned_process.serial_su2 import OwnedSu2Process
        from whisper.standalone_windows import _wait
        facts=_wait(OwnedSu2Process(binary,before,root,root/'stdout.log',root/'stderr.log',timeout_seconds=timeout_s),None)
        if facts['status']!='completed' or not facts['executable_unchanged']:raise RuntimeError('Native SU2_DEF did not complete under owned execution.')
    else:
        outcome=serial_process(command=[str(binary),'case.cfg'],working_directory=root,
            stdout_path=root/'stdout.log',stderr_path=root/'stderr.log',timeout_seconds=timeout_s)
        if outcome.status!='completed':raise RuntimeError('Native SU2_DEF failed: '+str(outcome.status))
    if hashlib.sha256(binary.read_bytes()).hexdigest()!=before:raise ValueError('SU2_DEF executable changed.')
    log=(root/'stdout.log').read_text(errors='replace')
    if not re.search(r'\b8\.5\.0\b',log):raise ValueError('SU2_DEF 8.5.0 required.')
    raw=(root/'deformed.su2').read_bytes()
    report=verify_deformation(reference,raw,packet['marker'],target)
    return raw,report
