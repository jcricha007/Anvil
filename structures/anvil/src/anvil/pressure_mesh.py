"""Generate an ANVIL solid volume inside a verified closed WHISPER wall.

The CFD volume is never used as a structural mesh. Only its retained oriented
wall triangulation is filled with a new C3D10 volume, preserving every facet.
"""
import hashlib
import json
import shutil
import sys
from pathlib import Path

import numpy as np
from pydantic import Field, FiniteFloat, model_validator

from .models import Record
from .cfd_transfer import _canonical, _digest
from .curved_transfer import surface
from .engineering_runs import new_run
from .mystran_native import _execute, NativeCheckError
from .native_workspace import native_workspace
from .shared_surface_transfer import shared_boundary
from .solids import SolidMesh, MAX_SOLID_ELEMENTS, MAX_SOLID_NODES, GAUSS, shape

REGION = 'CFD exterior'
MODEL = 'filled homogeneous continuum; skins, internal structure and free-flight restraints are not inferred'
PRECISION = 'calculix-dat-rounding-intervals'


class PressureMeshRequest(Record):
    mesh_size_m: FiniteFloat = Field(default=.03, gt=0, le=100)
    fixture_min_m: tuple[FiniteFloat, FiniteFloat, FiniteFloat] | None = None
    fixture_max_m: tuple[FiniteFloat, FiniteFloat, FiniteFloat] | None = None

    @model_validator(mode='after')
    def valid_fixture(self):
        if (self.fixture_min_m is None) != (self.fixture_max_m is None):
            raise ValueError('Provide both fixture corners or leave both blank.')
        if self.fixture_min_m is not None and any(a >= b for a, b in zip(self.fixture_min_m, self.fixture_max_m)):
            raise ValueError('Fixture minimum coordinates must be below maximum coordinates.')
        return self


def node_selections(mesh, request):
    points = np.asarray(mesh.nodes)
    selections = {}
    for axis, label in enumerate('xyz'):
        tolerance = max(float(np.ptp(points[:, axis]))*1e-9, 1e-12)
        for name, limit in (('min', points[:, axis].min()), ('max', points[:, axis].max())):
            ids = np.flatnonzero(abs(points[:, axis]-limit) <= tolerance).tolist()
            if len(ids) <= 30000: selections[label+name] = ids
    if request.fixture_min_m is not None:
        ids = np.flatnonzero(np.all((points >= request.fixture_min_m) & (points <= request.fixture_max_m), axis=1)).tolist()
        if not 3 <= len(ids) <= 30000:
            raise ValueError('The fixture box must select 3 to 30,000 nodes. No restraints were guessed.')
        selections['User fixture'] = ids
    return selections


def boundary_volume(packet, *, checkpoint=lambda: None):
    skin = surface(packet['points_m'], packet['triangles'], checkpoint=checkpoint)
    if skin['boundary_loops']:
        raise ValueError('Structural volume preparation requires a closed CFD wall; open patches cannot be filled.')
    xyz = skin['xyz']-skin['x'].mean(axis=0)
    volume = float(np.einsum('ij,ij->i', xyz[:, 0], np.cross(xyz[:, 1], xyz[:, 2])).sum()/6)
    if not np.isfinite(volume) or volume <= 0:
        raise ValueError('CFD wall must enclose positive volume with outward normals.')
    return skin, volume


def _verify_mesh(packet, mesh, *, checkpoint=lambda: None):
    skin, source_volume = boundary_volume(packet, checkpoint=checkpoint)
    shared_boundary(packet, mesh, REGION, checkpoint=checkpoint)
    xyz = np.asarray(mesh.nodes)[np.asarray(mesh.tetrahedra)]
    volume = 0.
    for point in GAUSS:
        checkpoint()
        _, derivative = shape(point)
        volume += np.linalg.det(np.einsum('eni,nj->eij', xyz, derivative)).sum()/24
    relative = abs(volume-source_volume)/source_volume
    if relative > 1e-8:
        raise ValueError('Structural volume does not match its retained CFD wall.')
    return dict(source_volume_m3=source_volume, mesh_volume_m3=float(volume), relative_volume_error=float(relative),
                wall_points=len(skin['x']), wall_triangles=len(skin['t']),
                nodes=len(mesh.nodes), elements=len(mesh.tetrahedra))


def generate_worker(folder):
    import gmsh
    from importlib.metadata import version
    from .solid_scene import exterior_faces
    from whisper.captured_project_setup import _read
    folder = Path(folder)
    request = PressureMeshRequest.model_validate_json(_read(folder/'request.json', 64*1024))
    packet = json.loads(_read(folder/'pressure.json', 64*1024**2))
    skin, volume = boundary_volume(packet)
    if volume/request.mesh_size_m**3 > MAX_SOLID_ELEMENTS*(3500/12000):
        raise ValueError('Requested volume spacing exceeds the structural element estimate; use a larger size.')
    if len(skin['x']) > MAX_SOLID_NODES or len(skin['t']) > 2*MAX_SOLID_ELEMENTS:
        raise ValueError('CFD wall is too large for the structural node/element budgets.')
    if version('gmsh') != '4.15.2':
        raise ValueError('Shared wall meshing requires Gmsh 4.15.2.')
    gmsh.initialize(['anvil-pressure-mesh', '-nopopup'], readConfigFiles=False, run=False)
    try:
        gmsh.option.setNumber('General.NumThreads', 1)
        tag = gmsh.model.addDiscreteEntity(2)
        gmsh.model.mesh.addNodes(2, tag, np.arange(1, len(skin['x'])+1), skin['x'].ravel())
        gmsh.model.mesh.addElementsByType(tag, 2, [], (skin['t']+1).ravel())
        loop = gmsh.model.geo.addSurfaceLoop([tag])
        gmsh.model.geo.addVolume([loop]); gmsh.model.geo.synchronize()
        for name, value in (('MeshSizeMin', min(.0001, request.mesh_size_m/10)),
                            ('MeshSizeMax', request.mesh_size_m), ('Algorithm3D', 10), ('SecondOrderLinear', 1)):
            gmsh.option.setNumber('Mesh.'+name, value)
        gmsh.model.mesh.generate(3); gmsh.model.mesh.optimize()
        from .solid_meshing import _check_mesh_budget
        _check_mesh_budget(gmsh)
        gmsh.model.mesh.setOrder(2)
        _check_mesh_budget(gmsh, quadratic=True)
        tags, coordinates, _ = gmsh.model.mesh.getNodes()
        tags = np.asarray(tags); coordinates = np.asarray(coordinates).reshape(-1, 3)
        _, _, connectivity = gmsh.model.mesh.getElements(3)
        connectivity = np.asarray(connectivity[0]).reshape(-1, 10)[:, [0, 1, 2, 3, 4, 5, 6, 7, 9, 8]]
        used = np.unique(connectivity)
        order = np.argsort(tags); tags = tags[order]; coordinates = coordinates[order]
        nodes = coordinates[np.searchsorted(tags, used)]
        tetrahedra = np.searchsorted(used, connectivity)
        # Validate element geometry/connectivity before constructing aliases.
        mesh = SolidMesh(nodes=nodes.tolist(), tetrahedra=tetrahedra.tolist(), face_regions={}, provenance={})
        mesh.face_regions[REGION] = [(e, f) for e, f, _ in exterior_faces(mesh)]
        evidence = _verify_mesh(packet, mesh)
        mesh.provenance['imported_node_sets'] = node_selections(mesh, request)
        mesh.provenance['pressure_mesh_request'] = request.model_dump(mode='json')
        mesh.provenance.update(gmsh_version='4.15.2', source='verified CFD wall, newly generated structural volume',
            shared_surface_sha256=_digest(dict(points_m=packet['points_m'], triangles=packet['triangles'])),
            pressure_sha256=_digest(packet), source_run_id=packet['source_run_id'],
            source_execution_sha256=packet['source_execution_sha256'],
            displacement_verification=PRECISION, boundary_verification=evidence, structural_model=MODEL)
        (folder/'mesh.json').write_text(mesh.model_dump_json(), encoding='utf-8')
    finally:
        gmsh.finalize()


def mesh_pressure_boundary(source, output, request=None, *, marker='aircraft', reference_pressure_pa=101325.,
                           allow_initially_converged=False, timeout_s=600, cancel_event=None):
    from whisper.pressure_exchange import export_pressure, inspect_pressure
    from whisper.models import ConvergenceCriteria
    from whisper.captured_project_setup import _read
    request = PressureMeshRequest.model_validate(request or {})
    if not np.isfinite(timeout_s) or not 0 < timeout_s <= 3600:
        raise ValueError('Meshing timeout must be in (0, 3600] seconds.')
    def checkpoint():
        if cancel_event is not None and cancel_event.is_set():
            raise InterruptedError('Pressure boundary meshing canceled.')
    checkpoint()
    folder = new_run(request, output, 'pressure-mesh')
    state = dict(format='anvil-pressure-mesh', schema_version=1, passed=False, status='running')
    try:
        source = Path(source)
        if (source/'pressure.json').is_file():
            packet = inspect_pressure(source, checkpoint=checkpoint)
            captured = export_pressure(source/'source', folder/'pressure', marker=packet['marker'],
                reference_pressure_pa=packet['reference_pressure_pa'],
                criteria=ConvergenceCriteria.model_validate(packet['criteria']),
                allow_initially_converged=packet['allow_initially_converged'], checkpoint=checkpoint)
            if captured != packet: raise ValueError('CFD source changed during pressure capture.')
        else:
            packet = export_pressure(source, folder/'pressure', marker=marker,
                reference_pressure_pa=reference_pressure_pa, allow_initially_converged=allow_initially_converged,
                checkpoint=checkpoint)
        boundary_volume(packet, checkpoint=checkpoint)
        (folder/'pressure.json').write_bytes(_canonical(packet))
        checkpoint()
        with native_workspace(folder, state, root_env='ANVIL_GMSH_WORK_ROOT', directory_name='anvil-gmsh') as work:
            if work != folder:
                for name in ('request.json', 'pressure.json'): shutil.copyfile(folder/name, work/name)
            _execute([sys.executable, '-m', 'anvil.pressure_mesh', str(work)], work, timeout_s, 'mesh',
                     solver_name='Gmsh', cancel_event=cancel_event)
        checkpoint()
        mesh_raw = _read(folder/'mesh.json', 128*1024**2)
        mesh = SolidMesh.model_validate_json(mesh_raw)
        checks = _verify_mesh(packet, mesh, checkpoint=checkpoint)
        state.update(status='verified', passed=True, request_sha256=_digest(request.model_dump(mode='json')),
                     pressure_sha256=_digest(packet), mesh_sha256=hashlib.sha256(mesh_raw).hexdigest(),
                     checks=checks)
        (folder/'pressure-mesh.json').write_bytes(_canonical(state))
        read_pressure_mesh(folder, checkpoint=checkpoint)
    except Exception as exc:
        state.update(status='canceled' if isinstance(exc, InterruptedError) or
                     (cancel_event is not None and cancel_event.is_set()) else 'failed', passed=False, error=str(exc))
        raise NativeCheckError(str(exc), folder) from exc
    finally:
        (folder/'pressure-mesh.json').write_bytes(_canonical(state))
    return folder


def read_pressure_mesh(directory, *, checkpoint=lambda: None):
    from whisper.pressure_exchange import inspect_pressure
    from whisper.captured_project_setup import _read, _no_link_path
    root = Path(directory); _no_link_path(root); checkpoint()
    state = json.loads(_read(root/'pressure-mesh.json', 128*1024))
    if (state.get('format'), state.get('schema_version'), state.get('status'), state.get('passed')) != (
            'anvil-pressure-mesh', 1, 'verified', True):
        raise ValueError('Pressure boundary mesh did not complete successfully.')
    packet = inspect_pressure(root/'pressure', checkpoint=checkpoint)
    request = PressureMeshRequest.model_validate_json(_read(root/'request.json', 64*1024))
    raw = _read(root/'mesh.json', 128*1024**2)
    if (state['pressure_sha256'] != _digest(packet) or state['request_sha256'] != _digest(request.model_dump(mode='json'))
            or state['mesh_sha256'] != hashlib.sha256(raw).hexdigest()
            or json.loads(_read(root/'pressure.json', 64*1024**2)) != packet):
        raise ValueError('Pressure boundary mesh input or output identity changed.')
    mesh = SolidMesh.model_validate_json(raw)
    checks = _verify_mesh(packet, mesh, checkpoint=checkpoint)
    provenance = mesh.provenance
    if (checks != state['checks'] or provenance.get('boundary_verification') != checks
            or provenance.get('pressure_mesh_request') != request.model_dump(mode='json')
            or provenance.get('gmsh_version') != '4.15.2' or provenance.get('displacement_verification') != PRECISION
            or provenance.get('structural_model') != MODEL
            or provenance.get('imported_node_sets') != node_selections(mesh, request)
            or provenance.get('pressure_sha256') != _digest(packet)
            or provenance.get('shared_surface_sha256') != _digest(dict(points_m=packet['points_m'], triangles=packet['triangles']))
            or provenance.get('source_run_id') != packet['source_run_id']
            or provenance.get('source_execution_sha256') != packet['source_execution_sha256']):
        raise ValueError('Pressure boundary mesh evidence does not replay.')
    checkpoint()
    return dict(directory=root, mesh=mesh, pressure=packet, report=state)


if __name__ == '__main__':
    generate_worker(Path(sys.argv[1]))
