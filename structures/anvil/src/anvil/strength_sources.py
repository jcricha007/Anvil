"""Adapters accept only archives independently replayed by their owning solver."""
from dataclasses import dataclass
from typing import Callable

import numpy as np

from .models import CaseError
from .io import case_digest
from .strength_models import digest


@dataclass
class StrengthSource:
    kind: str
    case_sha256: str
    evidence_sha256: str
    materials: dict
    material_ids: list[str]
    stress: np.ndarray
    location: Callable[[int], dict]


def _material(value, kind):
    data = value.model_dump(mode='json')
    return dict(kind=kind, sha256=digest(data), elastic_material=data)


def read_strength_source(kind, directory, *, checkpoint=lambda: None):
    checkpoint()
    if kind == 'solid':
        from .solid_archives import read_solid_run
        loaded = read_solid_run(directory, checkpoint=checkpoint)
    elif kind == 'shell':
        from .shell_native import read_shell_run
        loaded = read_shell_run(directory, checkpoint=checkpoint)
    elif kind == 'laminate_section':
        from .composite_laminate_archives import read_laminate_run
        loaded = read_laminate_run(directory, checkpoint=checkpoint)
    elif kind == 'airframe_shell':
        from .airframe_shell_native import read_airframe_shell_run
        loaded = read_airframe_shell_run(directory, checkpoint=checkpoint)
    elif kind == 'layered_composite':
        from .layered_composite_native import read_layered_composite_run
        loaded = read_layered_composite_run(directory, checkpoint=checkpoint)
    else:
        raise CaseError('Unsupported strength source; select a checked linear static archive.')
    return source_from_checked(kind, loaded, checkpoint=checkpoint)


def source_from_checked(kind, loaded, *, checkpoint=lambda: None):
    """Internal adapter; callers must first use the owning independent archive reader."""
    case = loaded.get('case', loaded.get('request'))
    result, report = loaded['result'], loaded['report']
    expected = {'solid': ('solid3d', 'solid_result'), 'shell': ('shell_panel', 'shell_result'),
        'laminate_section': ('composite_laminate_section', 'composite_laminate_result'),
        'airframe_shell': ('airframe_shell', 'airframe_shell_result'),
        'layered_composite': ('layered_composite_case', 'layered_composite_result')}
    if (kind not in expected or (case.kind, result.get('kind')) != expected[kind]
            or result.get('units') != 'SI'):
        raise CaseError('Strength source case/result kind or SI convention does not match.')
    identity = case_digest(case)
    if kind == 'laminate_section':
        from .composite_laminates import request_digest
        identity = request_digest(case)
    if (result.get('passed') is not True or report.get('passed') is not True
            or result.get('request_sha256') != identity or report.get('request_sha256') != identity):
        raise CaseError('Strength requires a complete physically checked case/result identity.')
    evidence = digest(dict(kind=kind, case_sha256=identity, native_report=report))
    materials, ids, locations = {}, [], []
    if kind == 'laminate_section':
        stresses = []
        used = {p.material for p in case.plies}
        materials = {key: _material(value, 'orthotropic_plane_stress')
                     for key, value in case.materials.items() if key in used}
        for ply in result['plies']:
            checkpoint()
            for face in ply['faces']:
                s1, s2, s12 = face['stress_12_pa']
                stresses.append([s1, s2, 0., s12, 0., 0.]); ids.append(ply['material'])
                locations.append(dict(ply_one_based=ply['ply'], face=face['face'], z_m=face['z_m'],
                    angle_deg=ply['angle_deg'], axes='ply material 1,2; plane stress'))
        stress = np.asarray(stresses)
        location = lambda index: dict(locations[index])
    else:
        stress = np.asarray(result['ip_stress_local_pa'] if kind == 'layered_composite' else result['ip_stress_pa'], float)
        expected_q = 4 if kind == 'solid' else 27
        if stress.ndim != 3 or stress.shape[1:] != (expected_q, 6):
            raise CaseError('Invalid unaveraged integration-point stress field.')
        ne, nq, _ = stress.shape
        patches, plies = {}, {}
        if kind in ('solid', 'shell'):
            materials = {'material': _material(case.material, 'isotropic')}
            element_ids = ['material']*ne
            if kind == 'solid':
                # Native solids use xx yy zz xy yz zx, unlike the S8/C3D20 adapter.
                if result.get('stress_components') != ['xx', 'yy', 'zz', 'xy', 'yz', 'zx']:
                    raise CaseError('Unknown solid stress component convention.')
                stress = stress[:, :, [0, 1, 2, 3, 5, 4]]
        elif kind == 'airframe_shell':
            element_ids = [None]*ne
            for patch in case.patches:
                key = 'patch:'+patch.name
                materials[key] = _material(patch.material, 'isotropic')
                for element in patch.elements:
                    element_ids[element] = key; patches[element] = patch.name
        elif kind == 'layered_composite':
            if result.get('tensor_components') != ['11', '22', '33', '12', '13', '23']:
                raise CaseError('Unknown layered material-axis stress component convention.')
            element_ply = result['element_ply']
            ply_ids = result['ply_material_ids']
            if len(element_ply) != ne or len(ply_ids) != len(case.plies):
                raise CaseError('Invalid layered element/ply assignment.')
            element_ids = []
            for element, ply in enumerate(element_ply):
                if type(ply) is not int or not 0 <= ply < len(case.plies):
                    raise CaseError('Unknown layered ply assignment.')
                if ply_ids[ply] != case.plies[ply].material_id:
                    raise CaseError('Layered material/frame binding mismatch.')
                element_ids.append(ply_ids[ply]); plies[element] = ply
            used = set(element_ids)
            materials = {key: _material(value, 'orthotropic_3d')
                         for key, value in case.materials.items() if key in used}
        else: raise CaseError('Unsupported strength source adapter.')
        if any(key not in materials for key in element_ids): raise CaseError('Unassigned strength material.')
        ids = [key for key in element_ids for _ in range(nq)]

        def location(index):
            element, qp = divmod(index, nq)
            data = dict(element_one_based=element+1, integration_point_one_based=qp+1,
                axes='ply material 1,2,3' if kind == 'layered_composite' else 'global Cartesian; invariant criteria')
            if kind == 'solid':
                from .solids import GAUSS, shape
                coordinates = np.asarray(case.mesh.nodes)[list(case.mesh.tetrahedra[element])]
                data['position_m'] = (shape(GAUSS[qp])[0] @ coordinates).tolist()
                data['natural_barycentric'] = GAUSS[qp].tolist()
            else:
                from .shell_native import G
                data['natural_rst'] = [float(G[qp % 3]), float(G[(qp//3) % 3]), float(G[qp//9])]
            if element in patches: data['patch'] = patches[element]
            if element in plies:
                ply = plies[element]; data['ply_one_based'] = ply+1
                data['axis_1'] = list(case.plies[ply].axis_1)
                data['axis_2'] = list(case.plies[ply].axis_2)
            return data
        stress = stress.reshape(-1, 6)
    if not len(stress) or len(stress) > 1000000 or not np.isfinite(stress).all():
        raise CaseError('Strength sample budget or finite-field check failed.')
    checkpoint()
    return StrengthSource(kind, identity, evidence, materials, ids, stress, location)
