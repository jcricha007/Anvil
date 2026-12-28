"""Full native experimental pair acceptance, to be run in one Linux environment.

Requires preCICE/pyprecice 3.4.0, serial SU2_CFD/SU2_DEF 8.5.0, CalculiX 2.23,
Gmsh 4.15.2, PyCCX 0.2.0, WHISPER and ANVIL. No runtime substitution or mocks.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import numpy as np
from validate_fsi_mesh_motion import reference_mesh


def failure_checks(root,bundle,solid,recipe,settings,binaries):
    """Exercise rejection paths with the actual native participant entry points."""
    from anvil.fsi_coupling import prepare_fsi,run_fsi,read_fsi_run
    checks={}
    for mode in ('cancel','deadline','displacement_limit','iteration_limit'):
        data=settings.model_dump()
        if mode=='deadline':data['total_timeout_s']=.001
        if mode=='displacement_limit':data['max_displacement_fraction']=1e-10
        if mode=='iteration_limit':data['max_iterations']=3
        pair=prepare_fsi(bundle,solid,recipe,data,root/('pair-'+mode),**binaries)
        class CancelAfterNativeCFD:
            triggered=False
            def is_set(self):
                self.triggered=(pair/'Fluid/iteration-0001/cfd/execution.json').is_file()
                return self.triggered
        cancel=CancelAfterNativeCFD() if mode=='cancel' else None
        expected=InterruptedError if mode=='cancel' else TimeoutError if mode=='deadline' else (ValueError,RuntimeError)
        try:run_fsi(pair,cancel_event=cancel)
        except expected:pass
        else:raise AssertionError('Native negative case unexpectedly passed: '+mode)
        report=json.loads((pair/'run.json').read_text())
        if report['passed'] or report['status']!=('canceled' if mode=='cancel' else 'failed'):
            raise AssertionError('Failed native pair received a successful status: '+mode)
        try:read_fsi_run(pair)
        except ValueError:pass
        else:raise AssertionError('Failed native pair reopened as verified: '+mode)
        if mode=='cancel' and not cancel.triggered:raise AssertionError('Cancellation did not reach native CFD.')
        if mode=='displacement_limit':
            if 'Calculated displacement exceeds' not in (pair/'Solid.stderr.log').read_text():
                raise AssertionError('Expected native displacement-cap failure was not observed.')
            if not (pair/'Solid/iteration-0001/solid/run.json').is_file():
                raise AssertionError('Displacement-cap case did not complete a native structural solve.')
        if mode=='iteration_limit' and not (pair/'Solid/iteration-0003/solid/run.json').is_file():
            raise AssertionError('Iteration-limit case failed before exercising the configured limit.')
        checks[mode]=dict(passed=True,status=report['status'],error=report['error'])
    return checks


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--su2-cfd',required=True);parser.add_argument('--su2-def',required=True);parser.add_argument('--calculix',required=True)
    parser.add_argument('--review-both', action='store_true',
                        help='also solve and replay a matched one-way pressure baseline')
    args=parser.parse_args()
    if not sys.platform.startswith('linux'):raise RuntimeError('Run the full native pair in Linux/WSL; no Windows preCICE fallback is available.')
    from anvil.coupling_participant import runtime
    runtime()  # Fail before any native CFD/FEA work if core/bindings are not qualified versions.
    from anvil.fsi_coupling import FSISettings,prepare_fsi,run_fsi,read_fsi_run
    from anvil.fsi_native import serial_process
    from anvil.solid_meshing import mesh_solid
    from anvil.solids import SolidGeometry,SolidMesh,SolidCase,SolidSupport
    from anvil.models import Material
    from whisper.models import AnalysisCase,ConvergenceCriteria
    from whisper.preparation import ExternalFlowRecipe,prepare_3d
    from whisper.adapters.su2 import execute_su2
    from whisper.pressure_exchange import export_pressure
    root=args.output.resolve();root.mkdir(parents=True,exist_ok=False)
    raw=reference_mesh();(root/'mesh.su2').write_bytes(raw)
    case=AnalysisCase(case_id='fsi-clamped-patch',backend='su2',fidelity=2,physics_recipe='steady-3d-euler',
        geometry=dict(uri='mesh.su2',sha256=hashlib.sha256(raw).hexdigest(),length_unit='m',
            coordinates=dict(forward='-x',up='+z'),boundary_names=['interface']),
        reference=dict(area_m2=1,length_m=1,moment_center_m=(0,0,0)),
        atmosphere=dict(altitude_m=0,pressure_pa=101325,temperature_k=288.15,density_kg_m3=101325/(287.058*288.15),dynamic_viscosity_pa_s=1.7894e-5),
        flow=dict(mach=.3,angle_of_attack_deg=0))
    (root/'case.json').write_text(case.model_dump_json(indent=2))
    # Dimensional energy residuals need a stricter density stopping threshold
    # than the general screening default. Keep all release gates unchanged.
    recipe=ExternalFlowRecipe(walls=['interface'],farfield=['farfield'],iterations=5000,convergence_residual_log10=-12)
    prepared=prepare_3d(root/'case.json',recipe,root/'prepared')
    execute_su2(case_path=prepared/'case.json',native_case=prepared/'native',config='case.cfg',output_directory=root/'baseline',
        executable=args.su2_cfd,timeout_seconds=300,process_runner=serial_process)
    export_pressure(root/'baseline',root/'pressure',marker='interface',reference_pressure_pa=100325,
        criteria=ConvergenceCriteria(),allow_initially_converged=True)
    meshed=mesh_solid(SolidGeometry(length_m=1,width_m=1,height_m=.1,mesh_size_m=.25),root/'meshing')
    mesh=SolidMesh.model_validate_json((meshed/'mesh.json').read_text());x=np.asarray(mesh.nodes)
    fixed=set(mesh.region_nodes('zmin'))
    fixed.update(i for i in mesh.region_nodes('zmax') if min(abs(x[i,0]),abs(x[i,0]-1),abs(x[i,1]),abs(x[i,1]-1))<1e-9)
    solid=SolidCase(mesh=mesh,material=Material(young_modulus_pa=1e7,poisson_ratio=0),supports=[SolidSupport(node=i) for i in sorted(fixed)])
    settings=FSISettings(region='zmax',max_iterations=30,solver_timeout_s=300,total_timeout_s=3600)
    binaries=dict(su2_cfd=args.su2_cfd,su2_def=args.su2_def,calculix=args.calculix)
    if args.review_both:
        from anvil.cfd_transfer import run_one_way
        from anvil.coupling_review import review_pair
        one_way = run_one_way(root/'pressure', solid, settings.region, root/'one-way',
                              executable=args.calculix, timeout_s=settings.solver_timeout_s)
    pair=prepare_fsi(root/'pressure',solid,recipe,settings,root/'pair',**binaries)
    report=run_fsi(pair)
    if read_fsi_run(pair)!=report:raise RuntimeError('Completed pair did not independently reopen.')
    fluid=json.loads((pair/'Fluid/result.json').read_text());structure=json.loads((pair/'Solid/result.json').read_text())
    final=fluid['accepted'][0]
    initial=json.loads((pair/'Fluid/iteration-0001/pressure.json').read_text())
    pressure=json.loads((pair/'Fluid'/f"iteration-{final['iteration']:04d}"/'pressure.json').read_text())
    displacement=float(np.linalg.norm(np.asarray(final['incoming'])))
    feedback=float(np.linalg.norm(np.asarray(pressure['absolute_pressure_pa'])-initial['absolute_pressure_pa']))
    passed=report['passed'] and fluid['rollbacks']>0 and structure['rollbacks']>0 and displacement>1e-10 and feedback>1e-6
    if not passed:raise RuntimeError('Full pair did not demonstrate nonzero deformation, pressure feedback and accepted implicit convergence.')
    negative=failure_checks(root,root/'pressure',solid,recipe,settings,binaries)
    acceptance=dict(passed=passed,pair=report,fluid_rollbacks=fluid['rollbacks'],solid_rollbacks=structure['rollbacks'],
        displacement_norm_m=displacement,pressure_feedback_norm_pa=feedback,
        native_failure_checks=negative,
        scope='coarse clamped-patch native integration only; not mesh-converged aeroelastic validation')
    if args.review_both:
        acceptance['dual_path_review'] = review_pair(one_way, pair)
    (root/'acceptance.json').write_text(json.dumps(acceptance,indent=2));print(json.dumps(acceptance,indent=2))


if __name__=='__main__':main()
