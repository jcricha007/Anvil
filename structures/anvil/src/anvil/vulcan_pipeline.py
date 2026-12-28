"""Reproducible, explicitly idealized Vulcan CFD -> static solid acceptance.

Native Euler screening releases loads only after normal WHISPER convergence
gates pass. Source CAD, numerical choices and structural assumptions are retained.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys
import threading
from typing import Literal

import numpy as np
from pydantic import Field, FiniteFloat, model_validator
from .models import Record, Material
from .solids import SolidMesh, SolidCase, SolidSupport, FACES, GAUSS, shape
from .cfd_transfer import _canonical, _digest, run_one_way, read_one_way_run
from .shared_surface_transfer import OPTIONS
from .mystran_native import _execute


STEP_SHA256 = '1219d169b0fa1e384f1a231692b60c99073a0d55bf17ae4d5cba7ee5c0c347cf'


class VulcanStudy(Record):
    profile: Literal['euler-screening'] = 'euler-screening'
    material: Material = Field(default_factory=lambda: Material(name='Demonstration isotropic continuum', young_modulus_pa=70e9, poisson_ratio=.33))
    clamp_x_min_m: FiniteFloat = .70
    clamp_x_max_m: FiniteFloat = .85
    clamp_half_width_m: FiniteFloat = Field(default=.08, gt=0)
    structural_body_size_m: FiniteFloat = Field(default=.03, ge=.01, le=.1)
    fluid_body_size_mm: FiniteFloat = Field(default=30, ge=5, le=50)
    fluid_ring_size_mm: FiniteFloat = Field(default=1, ge=.2, le=2)
    mach: FiniteFloat = Field(default=.3, gt=0, le=2)
    angle_of_attack_deg: FiniteFloat = Field(default=2, ge=-10, le=10)
    spatial_order: Literal[1, 2] = 1
    flight_iterations: int = Field(default=3500, ge=100, le=20000)
    flight_cfl: FiniteFloat = Field(default=3, gt=0, le=100)
    mesh_timeout_s: FiniteFloat = Field(default=1200, gt=0, le=3600)
    solver_timeout_s: FiniteFloat = Field(default=3600, gt=0, le=3600)

    @model_validator(mode='after')
    def check_band(self):
        if not 0 < self.clamp_x_min_m < self.clamp_x_max_m < 1.5:
            raise ValueError('Choose an ordered clamp band within the fuselage length.')
        return self


def write(path, value):
    Path(path).write_bytes(_canonical(value))


def validate_step(path):
    from whisper.airframe_sample import validate_sample_step
    path = validate_sample_step(path)
    if hashlib.sha256(path.read_bytes()).hexdigest() != STEP_SHA256:
        raise ValueError('Vulcan source identity changed.')
    return path


def assumptions(study):
    return dict(structural_model='one homogeneous filled CAD continuum; not skins, spars or composite layups',
        restraints='XYZ clamp of nodes in the declared central fuselage band; fixture test, not free flight',
        material=study.material.model_dump(mode='json'),
        clamp_x_range_m=[study.clamp_x_min_m, study.clamp_x_max_m], clamp_half_width_m=study.clamp_half_width_m,
        geometry='source CAD unchanged; structural volume uses the exact retained CFD wall triangulation',
        interpolation='C3D10 with straight mid-edge geometry; linear CFD pressure integrated against quadratic face shape functions',
        displacement_verification='native E13.6 displacement rounding intervals propagated through strain gradients; raw discrepancy retained',
        load_case=f'steady Euler, spatial order {study.spatial_order}, Mach {study.mach:g}, alpha {study.angle_of_attack_deg:g} deg, 101325 Pa opposing pressure',
        qualification='software integration demonstration; no aircraft strength, mesh independence or flight qualification')


def structural_worker(directory):
    """Fill the retained CFD wall with a structural volume; preserve its facets."""
    import gmsh
    from importlib.metadata import version
    from whisper.pressure_exchange import read_surface
    from .curved_transfer import surface
    directory = Path(directory)
    study = VulcanStudy.model_validate_json((directory/'study.json').read_bytes())
    source = validate_step(directory/'source.step')
    fluid_raw = (directory/'fluid/mesh.su2').read_bytes()
    _, points, triangles = read_surface(fluid_raw, 'aircraft')
    skin = surface(points, triangles)
    if skin['boundary_loops'] != 0: raise ValueError('Vulcan structural boundary must be closed.')
    if version('gmsh') != '4.15.2': raise ValueError('Vulcan acceptance requires Gmsh 4.15.2.')
    gmsh.initialize(['anvil-vulcan', '-nopopup'], readConfigFiles=False)
    try:
        gmsh.option.setNumber('General.NumThreads', 1)
        gmsh.option.setString('Geometry.OCCTargetUnit', 'M')
        gmsh.model.occ.importShapes(str(source), highestDimOnly=True)
        gmsh.model.occ.synchronize()
        bodies = gmsh.model.getEntities(3)
        if len(bodies) != 1: raise ValueError('Pinned Vulcan must import as one closed solid.')
        cad_volume = gmsh.model.occ.getMass(*bodies[0])
        gmsh.clear()
        tag = gmsh.model.addDiscreteEntity(2)
        gmsh.model.mesh.addNodes(2, tag, np.arange(1, len(points)+1), points.ravel())
        gmsh.model.mesh.addElementsByType(tag, 2, [], (np.asarray(triangles)+1).ravel())
        loop = gmsh.model.geo.addSurfaceLoop([tag]); gmsh.model.geo.addVolume([loop]); gmsh.model.geo.synchronize()
        for name, value in [('MeshSizeMin', .0001), ('MeshSizeMax', study.structural_body_size_m),
                            ('Algorithm3D', 10), ('SecondOrderLinear', 1)]:
            gmsh.option.setNumber('Mesh.'+name, value)
        gmsh.model.mesh.generate(3); gmsh.model.mesh.optimize()
        types, element_tags, _ = gmsh.model.mesh.getElements(3)
        if list(types) != [4] or len(element_tags[0]) > 75000:
            raise ValueError('Vulcan structural mesh exceeds 75,000 tetrahedra.')
        minimum_quality = float(np.min(gmsh.model.mesh.getElementQualities(element_tags[0], 'minSICN')))
        if minimum_quality <= 0: raise ValueError('Structural tetrahedra have nonpositive signed quality.')
        gmsh.model.mesh.setOrder(2)
        tags, coordinates, _ = gmsh.model.mesh.getNodes()
        tags = np.asarray(tags); coordinates = np.asarray(coordinates).reshape(-1, 3)
        types, _, connectivity = gmsh.model.mesh.getElements(3)
        if list(types) != [11]: raise ValueError('Expected C3D10 tetrahedra.')
        connectivity = np.asarray(connectivity[0]).reshape(-1, 10)[:, [0, 1, 2, 3, 4, 5, 6, 7, 9, 8]]
        used = np.unique(connectivity); order = np.argsort(tags); tags = tags[order]; coordinates = coordinates[order]
        nodes = coordinates[np.searchsorted(tags, used)]
        if len(nodes) > 150000: raise ValueError('Vulcan structural mesh exceeds 150,000 nodes.')
        tetrahedra = np.searchsorted(used, connectivity)
        faces = {}
        for e, row in enumerate(tetrahedra):
            for f, local in enumerate(FACES, 1):
                faces.setdefault(tuple(sorted(row[list(local[:3])])), []).append((e, f))
        exterior = [pairs[0] for pairs in faces.values() if len(pairs) == 1]
        volume = 0.
        for l in GAUSS:
            _, derivative = shape(l)
            volume += np.linalg.det(np.einsum('eni,nj->eij', nodes[tetrahedra], derivative)).sum()/24
        if abs(volume-cad_volume)/cad_volume > .02:
            raise ValueError('Shared faceted volume differs from source CAD by more than 2%.')
        provenance = dict(source_step_sha256=STEP_SHA256, gmsh_version=version('gmsh'),
            displacement_verification='calculix-dat-rounding-intervals',
            cad_volume_m3=cad_volume, mesh_volume_m3=float(volume), minimum_signed_quality=minimum_quality,
            fluid_mesh_sha256=hashlib.sha256(fluid_raw).hexdigest(),
            shared_surface_sha256=_digest(dict(points_m=points.tolist(), triangles=triangles)),
            assumptions=assumptions(study), study_sha256=_digest(study.model_dump(mode='json')))
        mesh = SolidMesh(nodes=nodes.tolist(), tetrahedra=tetrahedra.tolist(), face_regions={'aircraft': exterior}, provenance=provenance)
        selected = np.flatnonzero((nodes[:, 0] >= study.clamp_x_min_m) & (nodes[:, 0] <= study.clamp_x_max_m)
                                  & (abs(nodes[:, 1]) <= study.clamp_half_width_m))
        case = SolidCase(name='Vulcan Euler screening | homogeneous continuum fixture', mesh=mesh,
                         material=study.material, supports=[SolidSupport(node=int(i)) for i in selected])
        # A manufactured unit pressure checks only interface identity/integration.
        # It is discarded; the saved case remains unloaded until CFD release.
        from .shared_surface_transfer import map_shared_pressure, OPTIONS
        packet = dict(format='whisper-pressure-surface', schema_version=1, units='SI', normal_convention='solid_outward',
                      points_m=points.tolist(), triangles=triangles, absolute_pressure_pa=[1.]*len(points), reference_pressure_pa=0.)
        map_shared_pressure(packet, case, 'aircraft', OPTIONS)
        write(directory/'case.json', case.model_dump(mode='json'))
        write(directory/'mesh-report.json', dict(passed=True, nodes=len(nodes), elements=len(tetrahedra),
               clamped_nodes=len(selected), provenance=provenance, case_sha256=_digest(case.model_dump(mode='json'))))
    finally:
        gmsh.finalize()

def flow_case(mesh, study):
    from whisper.models import AnalysisCase
    return AnalysisCase(case_id='vulcan-'+study.profile, backend='su2', fidelity=2, physics_recipe='steady-3d-euler',
        geometry=dict(uri='fluid/mesh.su2', sha256=hashlib.sha256(Path(mesh).read_bytes()).hexdigest(),
                      length_unit='m', coordinates=dict(forward='-x', up='+z'), boundary_names=['aircraft']),
        reference=dict(area_m2=.3, length_m=1.621070778, moment_center_m=(.8, 0, 0)),
        atmosphere=dict(altitude_m=0, pressure_pa=101325, temperature_k=288.15,
                        density_kg_m3=101325/(287.058*288.15), dynamic_viscosity_pa_s=1.7894e-5),
        flow=dict(mach=study.mach, angle_of_attack_deg=study.angle_of_attack_deg))


def fluid_worker(directory):
    from whisper.workbench.cfd_mesh3d import generate_step_mesh, Mesh3dSettings
    root = Path(directory)
    request = json.loads((root/'request.json').read_bytes())
    result = generate_step_mesh(Path(request['source']), root, Mesh3dSettings(**request['settings']),
                                job_id=request['job_id'], read_config_files=False)
    write(root/'result.json', result)
    if result['status'] != 'completed': raise ValueError('Vulcan fluid meshing failed.')


def flow_recipe(study):
    from whisper.preparation import ExternalFlowRecipe
    return ExternalFlowRecipe(walls=['aircraft'], farfield=['farfield'], iterations=study.flight_iterations,
        cfl=study.flight_cfl, spatial_order=study.spatial_order, convergence_residual_log10=-9,
        dimensionalization='FREESTREAM_PRESS_EQ_ONE')


RECEIPT_FILES = {'source.step', 'study.json', 'assumptions.json', 'case.json', 'mesh-report.json',
                 'fluid/mesh.su2', 'fluid/mesh_metadata.json', 'cfd-case.json'}


def read_vulcan(directory, *, checkpoint=lambda: None):
    """Reopen without solvers; bind CAD and study to independently replayed CFD/FEA."""
    from whisper.captured_project_setup import _read, _no_link_path
    from whisper.models import RunManifest
    from whisper.preparation import configuration
    root = Path(directory); _no_link_path(root); checkpoint()
    state = json.loads(_read(root/'acceptance.json', 1024**2))
    if (state.get('format') != 'anvil-vulcan-acceptance' or state.get('schema_version') != 1
            or state.get('passed') is not True or state.get('status') != 'verified' or state.get('stage') != 'complete'):
        raise ValueError('Vulcan acceptance did not complete successfully.')
    receipt = json.loads(_read(root/'receipt.json', 64*1024))
    if receipt.get('format') != 'anvil-vulcan-inputs' or set(receipt.get('files', {})) != RECEIPT_FILES:
        raise ValueError('Vulcan input inventory mismatch.')
    for name in sorted(RECEIPT_FILES):
        checkpoint()
        if hashlib.sha256(_read(root/name, 512*1024**2)).hexdigest() != receipt['files'][name]:
            raise ValueError('Vulcan input checksum mismatch: '+name)
    validate_step(root/'source.step')
    study = VulcanStudy.model_validate_json(_read(root/'study.json', 64*1024))
    if state.get('assumptions') != assumptions(study) or json.loads(_read(root/'assumptions.json', 64*1024)) != assumptions(study):
        raise ValueError('Vulcan assumptions do not match the captured study.')
    case = SolidCase.model_validate_json(_read(root/'case.json', 16*1024**2))
    provenance = case.mesh.provenance
    mesh_report = json.loads(_read(root/'mesh-report.json', 1024**2))
    if (provenance.get('source_step_sha256') != STEP_SHA256
            or provenance.get('study_sha256') != _digest(study.model_dump(mode='json'))
            or provenance.get('assumptions') != assumptions(study)
            or mesh_report.get('case_sha256') != _digest(case.model_dump(mode='json'))
            or mesh_report.get('provenance') != provenance or mesh_report.get('passed') is not True
            or provenance.get('displacement_verification') != 'calculix-dat-rounding-intervals'
            or provenance.get('fluid_mesh_sha256') != receipt['files']['fluid/mesh.su2']
            or mesh_report.get('nodes') != len(case.mesh.nodes) or mesh_report.get('elements') != len(case.mesh.tetrahedra)):
        raise ValueError('Vulcan structural provenance mismatch.')
    expected_supports = [SolidSupport(node=i) for i, p in enumerate(case.mesh.nodes)
        if study.clamp_x_min_m <= p[0] <= study.clamp_x_max_m and abs(p[1]) <= study.clamp_half_width_m]
    if (case.material != study.material or case.supports != expected_supports or case.forces or case.surface_loads
            or mesh_report.get('clamped_nodes') != len(expected_supports)):
        raise ValueError('Vulcan structural assumptions differ from the unloaded case.')
    relative = state.get('archive', '')
    parts = Path(relative).parts
    if len(parts) != 2 or parts[0] != 'fea' or not parts[1].startswith('one-way-') or '\\' in relative:
        raise ValueError('Unsafe Vulcan coupled archive path.')
    loaded = read_one_way_run(root/relative, checkpoint=checkpoint)
    unloaded = SolidCase.model_validate_json(_read(root/relative/'unloaded-case.json', 16*1024**2))
    if unloaded != case or loaded['transfer']['mapping_options'] != OPTIONS:
        raise ValueError('Vulcan transfer is not bound to its captured structural study.')
    expected = flow_case(root/'fluid/mesh.su2', study)
    if json.loads(_read(root/'cfd-case.json', 128*1024)) != expected.model_dump(mode='json'):
        raise ValueError('Vulcan fluid case mismatch.')
    expected.geometry.uri = 'native/mesh.su2'
    manifest = RunManifest.model_validate_json(_read(root/relative/'cfd/source/manifest.json', 2*1024**2))
    if manifest.case != expected or loaded['pressure']['reference_pressure_pa'] != 101325:
        raise ValueError('Vulcan native CFD state mismatch.')
    cfg, _ = configuration(expected, root/'fluid/mesh.su2', flow_recipe(study))
    if _read(root/relative/'cfd/source/inputs/case.cfg', 1024**2).decode('utf-8') != cfg:
        raise ValueError('Vulcan native CFD numerical recipe mismatch.')
    if state.get('transfer') != loaded['transfer'] or state.get('native_checks') != loaded['result']['checks']:
        raise ValueError('Vulcan acceptance results do not replay.')
    metrics = dict(source_step_sha256=STEP_SHA256, profile=study.profile,
        max_displacement_m=float(np.linalg.norm(loaded['result']['displacement_m'], axis=1).max()),
        max_nodal_von_mises_pa=max(loaded['result']['nodal_von_mises_pa']),
        pressure_points=len(loaded['pressure']['points_m']), structural_nodes=len(case.mesh.nodes), structural_elements=len(case.mesh.tetrahedra))
    if any(state.get(key) != value for key, value in metrics.items()):
        raise ValueError('Vulcan summary metrics do not replay.')
    return loaded


def open_view(loaded):
    from PySide6 import QtWidgets as Q
    from .solid_qt_ui import SolidWorkbench
    app = Q.QApplication.instance() or Q.QApplication([])
    window = SolidWorkbench(); window.load_review(loaded)
    window.undeformed.setChecked(True); window.deformation.setValue(20)
    window.show(); window.camera('iso'); window.plotter.camera.zoom(1.35); window.plotter.render(); app.exec()


def run_vulcan(source, output, study, *, su2, calculix, cancel_event=None, cfd_run=None):
    from whisper.workbench.cfd_mesh3d import Mesh3dSettings, validate_mesh_result
    from dataclasses import asdict
    from whisper.preparation import prepare_3d
    from whisper.standalone_windows import execute_prepared
    from whisper.su2_results import assess_su2_run
    from whisper.pressure_exchange import export_pressure
    source = validate_step(source); study = VulcanStudy.model_validate(study)
    root = Path(output).resolve(); root.mkdir(parents=True, exist_ok=False)
    event = cancel_event or threading.Event()
    def checkpoint():
        if event.is_set(): raise InterruptedError('Vulcan pipeline canceled.')
    state = dict(format='anvil-vulcan-acceptance', schema_version=1, passed=False, status='running', stage='capture')
    def stage(name):
        checkpoint(); state['stage'] = name; write(root/'acceptance.json', state)
        print('Vulcan: '+name, flush=True)
    try:
        shutil.copyfile(source, root/'source.step')
        if hashlib.sha256((root/'source.step').read_bytes()).hexdigest() != STEP_SHA256:
            raise ValueError('Vulcan source changed during capture.')
        write(root/'study.json', study.model_dump(mode='json')); write(root/'assumptions.json', assumptions(study))
        stage('fluid-mesh')
        fluid = root/'fluid'; fluid.mkdir()
        settings = Mesh3dSettings(body_size_mm=study.fluid_body_size_mm, refine_narrow_features=True,
                    narrow_feature_size_mm=study.fluid_ring_size_mm, feature_transition_mm=50, algorithm_3d=10,
                    max_seconds=study.mesh_timeout_s)
        write(fluid/'request.json', dict(source=str(root/'source.step'), settings=asdict(settings), job_id='anvil-vulcan'))
        _execute([sys.executable, '-m', 'anvil.vulcan_pipeline', 'fluid-worker', str(fluid)], fluid,
                 study.mesh_timeout_s, 'fluid-mesh', solver_name='WHISPER Gmsh', cancel_event=event)
        metadata = json.loads((fluid/'result.json').read_bytes())
        mesh, _, _ = validate_mesh_result(metadata, expected_job_id='anvil-vulcan')
        if metadata['source']['sha256'] != STEP_SHA256: raise ValueError('Fluid CAD identity mismatch.')
        state['mesh_warnings'] = metadata['warnings']; state['minimum_fluid_quality'] = metadata['minimum_signed_quality']
        stage('structural-mesh')
        _execute([sys.executable, '-m', 'anvil.vulcan_pipeline', 'mesh-worker', str(root)], root,
                 study.mesh_timeout_s, 'structural-mesh', solver_name='Vulcan Gmsh', cancel_event=event)
        case = SolidCase.model_validate_json((root/'case.json').read_bytes())
        stage('cfd-solve')
        cfd = flow_case(mesh, study); write(root/'cfd-case.json', cfd.model_dump(mode='json'))
        recipe = flow_recipe(study)
        prepared = prepare_3d(root/'cfd-case.json', recipe, root/'prepared')
        if cfd_run is None:
            cfd_root = root/'cfd'
            execute_prepared(prepared, cfd_root, executable=su2, timeout_seconds=study.solver_timeout_s, cancel=event)
            state['cfd_execution'] = 'new native execution'
        else:
            from whisper.captured_project_setup import _read
            from whisper.models import AnalysisCase, RunManifest
            cfd_root = Path(cfd_run).resolve()
            # Reuse only the identical numerical case and exact prepared mesh/CFG.
            # Pressure export below rechecks convergence and freezes all evidence.
            expected = AnalysisCase.model_validate_json((prepared/'case.json').read_bytes())
            prior = RunManifest.model_validate_json(_read(cfd_root/'manifest.json', 2*1024**2))
            if prior.case != expected or any(_read(cfd_root/'inputs'/name, 512*1024**2) != (prepared/'native'/name).read_bytes()
                                            for name in ('case.cfg', 'mesh.su2')):
                raise ValueError('Retained CFD run does not match the current Vulcan case, mesh and numerical recipe.')
            state['cfd_execution'] = 'reused identical verified native execution'
        assessment = assess_su2_run(cfd_root); write(root/'cfd-assessment.json', assessment.model_dump(mode='json'))
        stage('pressure-release')
        packet = export_pressure(cfd_root, root/'pressure', marker='aircraft',
                    reference_pressure_pa=101325, checkpoint=checkpoint)
        stage('transfer-and-structural-solve')
        archive = run_one_way(root/'pressure', case, 'aircraft', root/'fea', executable=calculix,
                    timeout_s=study.solver_timeout_s, mapping_options=OPTIONS, cancel_event=event)
        loaded = read_one_way_run(archive, checkpoint=checkpoint)
        state.update(passed=True, status='verified', stage='complete', source_step_sha256=STEP_SHA256,
            profile=study.profile, archive=archive.relative_to(root).as_posix(), assumptions=assumptions(study),
            max_displacement_m=float(np.linalg.norm(loaded['result']['displacement_m'], axis=1).max()),
            max_nodal_von_mises_pa=max(loaded['result']['nodal_von_mises_pa']),
            pressure_points=len(packet['points_m']), structural_nodes=len(case.mesh.nodes), structural_elements=len(case.mesh.tetrahedra),
            transfer=loaded['transfer'], native_checks=loaded['result']['checks'])
        write(root/'receipt.json', dict(format='anvil-vulcan-inputs', files={
            name: hashlib.sha256((root/name).read_bytes()).hexdigest() for name in sorted(RECEIPT_FILES)}))
        write(root/'acceptance.json', state)
        read_vulcan(root, checkpoint=checkpoint)
        return root
    except BaseException as exc:
        state.update(status='canceled' if event.is_set() or isinstance(exc, (KeyboardInterrupt, InterruptedError)) else 'failed', error=str(exc), passed=False)
        raise
    finally:
        write(root/'acceptance.json', state)


def main():
    if len(sys.argv) == 3 and sys.argv[1] == 'mesh-worker':
        structural_worker(Path(sys.argv[2])); return
    if len(sys.argv) == 3 and sys.argv[1] == 'fluid-worker':
        fluid_worker(Path(sys.argv[2])); return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--step', type=Path); parser.add_argument('--output', type=Path)
    parser.add_argument('--study', type=Path, help='Explicit VulcanStudy JSON; defaults to the documented Euler screening fixture')
    parser.add_argument('--su2'); parser.add_argument('--calculix')
    parser.add_argument('--cfd-run', type=Path, help='Reuse an identical captured native CFD run after replay; never reuse an unverified field file')
    parser.add_argument('--inspect', type=Path, help='Replay a retained Vulcan acceptance without solvers')
    parser.add_argument('--view', action='store_true', help='Open checked pressure, stress and displacement in ANVIL')
    args = parser.parse_args()
    if args.inspect:
        if any((args.step, args.output, args.study, args.su2, args.calculix, args.cfd_run)):
            parser.error('--inspect cannot be combined with run inputs')
        loaded = read_vulcan(args.inspect)
        print('Vulcan CFD and FEA evidence replay passed.', flush=True)
        if args.view: open_view(loaded)
        return
    if not all((args.step, args.output, args.su2, args.calculix)):
        parser.error('Run requires --step, --output, --su2 and --calculix')
    study = VulcanStudy.model_validate_json(args.study.read_bytes()) if args.study else VulcanStudy()
    root = run_vulcan(args.step, args.output, study, su2=args.su2, calculix=args.calculix, cfd_run=args.cfd_run)
    print(root, flush=True)
    if args.view: open_view(read_vulcan(root))


if __name__ == '__main__': main()
