"""Pure services for the guided CFD load-case desktop workflow."""
from pathlib import Path
import shutil
import tempfile

from .cfd_transfer import _digest, map_pressure, run_one_way, read_one_way_run
from .solids import SolidCase, SolidSupport
from .models import Material
from .solid_scene import exterior_faces


ALL_EXTERIOR = 'CFD exterior'


def prepare_case(mesh, *, material, support_region=None, existing_supports=(), name='CFD pressure study'):
    """Create an unloaded study; never clear or mutate the active case."""
    data = mesh.model_dump(mode='json')
    data['face_regions'][ALL_EXTERIOR] = [(e, f) for e, f, _ in exterior_faces(mesh)]
    supports = ([SolidSupport(node=i) for i in mesh.region_nodes(support_region)]
                if support_region else list(existing_supports))
    return SolidCase(name=name, mesh=data, material=Material.model_validate(material), supports=supports)


def preview_pressure(source, case, region, output, *, marker, reference_pressure_pa,
                     mapping_options, cancel_event=None, allow_initially_converged=False):
    from whisper.pressure_exchange import inspect_pressure, export_pressure
    def checkpoint():
        if cancel_event is not None and cancel_event.is_set():
            raise InterruptedError('CFD load preview canceled.')
    checkpoint()
    case = SolidCase.model_validate(case.model_dump(mode='json'))
    source = Path(source).resolve()
    owned_folder = None
    try:
        if (source/'pressure.json').is_file():
            bundle = source
            packet = inspect_pressure(bundle, checkpoint=checkpoint)
        else:
            output = Path(output).resolve(); output.mkdir(parents=True, exist_ok=True)
            owned_folder = Path(tempfile.mkdtemp(prefix='cfd-preview-', dir=output))
            bundle = owned_folder/'pressure'
            packet = export_pressure(source, bundle, marker=marker,
                                     reference_pressure_pa=reference_pressure_pa, checkpoint=checkpoint,
                                     allow_initially_converged=allow_initially_converged)
        mapped, audit = map_pressure(packet, case, region, mapping_options=mapping_options, checkpoint=checkpoint)
        checkpoint()
        return dict(bundle=str(bundle), packet=packet, audit=audit, case=case, mapped=mapped)
    except BaseException as exc:
        if owned_folder is not None:
            try:
                shutil.rmtree(owned_folder)
            except OSError as cleanup_error:
                exc.add_note(f'Could not remove incomplete private preview {owned_folder}: {cleanup_error}')
        raise


def solve_preview(preview, current_case, region, mapping_options, output, *, executable=None,
                  timeout_s=120, cancel_event=None):
    def checkpoint():
        if cancel_event is not None and cancel_event.is_set():
            raise InterruptedError('CFD pressure solve review canceled.')
    checkpoint()
    audit = preview['audit']
    from .curved_transfer import SurfaceTransferOptions
    from .shared_surface_transfer import OPTIONS
    if mapping_options == OPTIONS:
        normalized = dict(OPTIONS)
    else:
        normalized = None if mapping_options is None else SurfaceTransferOptions.model_validate(mapping_options).model_dump(mode='json')
    if (_digest(current_case.model_dump(mode='json')) != audit['source_case_sha256']
            or region != audit['region'] or normalized != audit.get('mapping_options')):
        raise ValueError('Study changed since preview; preview the pressure transfer again.')
    directory = run_one_way(preview['bundle'], current_case, region, output,
                            mapping_options=normalized, executable=executable,
                            timeout_s=timeout_s, cancel_event=cancel_event,
                            expected_pressure_sha256=audit['pressure_sha256'],
                            expected_case_sha256=audit['source_case_sha256'])
    return read_one_way_run(directory, checkpoint=checkpoint)


def pressure_grid(packet):
    """Reference-coordinate CFD pressure surface; never a structural stress field."""
    import numpy as np
    import pyvista as pv
    triangles = np.asarray(packet['triangles'], dtype=int)
    mesh = pv.PolyData(np.asarray(packet['points_m'], float),
                       np.column_stack((np.full(len(triangles), 3), triangles)).ravel())
    mesh['Gauge pressure Pa'] = np.asarray(packet['absolute_pressure_pa'])-packet['reference_pressure_pa']
    return mesh


def workflow_worker(messages, action, arguments):
    """Workers receive immutable snapshots, never Qt objects."""
    try:
        if action == 'preview': value = preview_pressure(**arguments)
        elif action == 'solve': value = solve_preview(**arguments)
        elif action == 'open':
            def checkpoint():
                if arguments['cancel_event'].is_set(): raise InterruptedError('Archive review canceled.')
            value = read_one_way_run(arguments['directory'], checkpoint=checkpoint)
        else: raise ValueError('Unknown pressure workflow action.')
        messages.put((action, value, None))
    except Exception as exc:
        messages.put((action, None, exc))
