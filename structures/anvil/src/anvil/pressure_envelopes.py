"""Replay verified pressure cases and compute scalar, same-mesh envelopes."""
import csv
import hashlib
import json
import tempfile
from pathlib import Path

import numpy as np

from .cfd_transfer import _digest, read_one_way_run

MAX_CASES = 16
SCOPE = ('Independent pressure-only linear-static cases on identical nodes and elements '
         'with the same isotropic elastic constants. Scalar maxima are not a combined '
         'equilibrium state or a strength assessment. Ties retain the first case.')


def _sources(sources):
    if not 2 <= len(sources) <= MAX_CASES:
        raise ValueError(f'Select 2 to {MAX_CASES} pressure cases.')
    normalized, labels, paths = [], set(), set()
    for source in sources:
        label = source['label'].strip()
        path = Path(source['directory']).absolute()
        if not label or len(label) > 80 or any(ord(c) < 32 for c in label):
            raise ValueError('Each case needs a printable label of 1 to 80 characters.')
        if label.casefold() in labels or path.resolve() in paths:
            raise ValueError('Case labels and archive directories must be unique.')
        labels.add(label.casefold()); paths.add(path.resolve())
        normalized.append(dict(label=label, directory=str(path)))
    return normalized


def _mesh_digest(mesh):
    digest = hashlib.sha256()
    for values, dtype in ((mesh.nodes, '<f8'), (mesh.tetrahedra, '<i8')):
        array = np.asarray(values, dtype=dtype)
        digest.update(str(array.shape).encode('ascii'))
        digest.update(array.tobytes())
    return digest.hexdigest()


def compare_pressure_cases(sources, *, expected_pins=None, checkpoint=lambda: None):
    """Replay every source independently, keeping only scalar extrema in memory.

    An expected pin list binds exports to the cases actually reviewed. Material
    labels and surface aliases may differ; node order, coordinates, connectivity
    and elastic constants must match. Different restraints remain explicit.
    """
    sources = _sources(sources)
    if expected_pins is not None and len(expected_pins) != len(sources):
        raise ValueError('Pressure case selection changed since comparison.')
    mesh = None
    fields, governing, cases, pins = {}, {}, [], []
    for index, source in enumerate(sources, 1):
        checkpoint()
        loaded = read_one_way_run(source['directory'], checkpoint=checkpoint)
        case, result, audit = loaded['case'], loaded['result'], loaded['transfer']
        if result.get('passed') is not True:
            raise ValueError('Every pressure case must pass independent replay.')
        current_mesh = _mesh_digest(case.mesh)
        current_material = (case.material.young_modulus_pa, case.material.poisson_ratio)
        if mesh is None:
            mesh, mesh_hash, material = case.mesh, current_mesh, current_material
        elif current_mesh != mesh_hash or current_material != material:
            raise ValueError('Pressure envelopes require identical mesh nodes/elements and elastic constants.')
        pin = _digest(dict(source=source, transfer=audit, native_report=loaded['report']))
        if expected_pins is not None and pin != expected_pins[index-1]:
            raise ValueError(f"Pressure case changed since comparison: {source['label']}")
        pins.append(pin)
        u = np.asarray(result['displacement_m'], dtype=float)
        vm = np.asarray(result['nodal_von_mises_pa'], dtype=float)
        ip = np.asarray(result['ip_von_mises_pa'], dtype=float)
        if (u.shape != (len(mesh.nodes), 3) or vm.shape != (len(mesh.nodes),)
                or ip.shape != (len(mesh.tetrahedra), 4)):
            raise ValueError('Pressure result fields do not match the structural mesh.')
        values = dict(displacement_m=np.linalg.norm(u, axis=1), nodal_von_mises_pa=vm,
                      element_peak_von_mises_pa=ip.max(axis=1))
        for name, value in values.items():
            if not np.isfinite(value).all() or np.any(value < 0):
                raise ValueError('Pressure result scalar fields must be finite and nonnegative.')
            if name not in fields:
                fields[name] = value.copy()
                governing[name] = np.full(value.shape, index, dtype=np.int32)
            else:
                higher = value > fields[name]
                fields[name][higher] = value[higher]
                governing[name][higher] = index
        packet = loaded['pressure']
        cases.append(dict(index=index, **source, evidence_sha256=pin,
            pressure_sha256=audit['pressure_sha256'], source_case_sha256=audit['source_case_sha256'],
            mapped_case_sha256=audit['mapped_case_sha256'],
            source_run_id=packet['source_run_id'], source_execution_sha256=packet['source_execution_sha256'],
            marker=packet['marker'], reference_pressure_pa=packet['reference_pressure_pa'],
            supports_sha256=_digest([s.model_dump(mode='json') for s in case.supports]),
            support_count=len(case.supports), material=case.material.model_dump(mode='json'),
            transfer=audit, checks=result['checks'],
            maxima={name: float(value.max()) for name, value in values.items()}))
        # Do not accumulate all source result arrays for large aircraft meshes.
        del loaded, case, result, audit, packet, u, vm, ip, values, value
        checkpoint()
    return dict(mesh=mesh, mesh_sha256=mesh_hash, fields=fields, governing=governing,
                sources=sources, pins=pins, cases=cases, scope=SCOPE)


def export_pressure_envelope(sources, output, *, expected_pins, checkpoint=lambda: None):
    """Recheck source pins before writing a new, derived CSV/report directory."""
    if expected_pins is None:
        raise ValueError('Review the pressure cases before exporting their envelope.')
    comparison = compare_pressure_cases(sources, expected_pins=expected_pins, checkpoint=checkpoint)
    checkpoint()
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix='pressure-envelope-', dir=output))
    fields, governing = comparison['fields'], comparison['governing']
    with (folder/'nodes.csv').open('w', newline='', encoding='utf-8') as stream:
        writer = csv.writer(stream)
        writer.writerow(['node_id', 'x_m', 'y_m', 'z_m', 'max_displacement_m', 'displacement_case',
                         'max_nodal_von_mises_pa', 'nodal_stress_case'])
        for i, xyz in enumerate(comparison['mesh'].nodes):
            if i % 1024 == 0: checkpoint()
            writer.writerow([i+1, *xyz, fields['displacement_m'][i], governing['displacement_m'][i],
                             fields['nodal_von_mises_pa'][i], governing['nodal_von_mises_pa'][i]])
    with (folder/'elements.csv').open('w', newline='', encoding='utf-8') as stream:
        writer = csv.writer(stream)
        writer.writerow(['element_id', 'max_integration_point_von_mises_pa', 'governing_case'])
        for i, value in enumerate(fields['element_peak_von_mises_pa']):
            if i % 1024 == 0: checkpoint()
            writer.writerow([i+1, value, governing['element_peak_von_mises_pa'][i]])
    checkpoint()
    manifest = dict(format='anvil-pressure-envelope-report', schema_version=1, units='SI',
        scope=SCOPE, mesh_sha256=comparison['mesh_sha256'], cases=comparison['cases'],
        node_count=len(comparison['mesh'].nodes), element_count=len(comparison['mesh'].tetrahedra),
        index_convention='CSV node, element and case identifiers are one-based.',
        evidence_policy='Derived report only; retain the listed CFD/FEA archives for independent replay.',
        files={name: hashlib.sha256((folder/name).read_bytes()).hexdigest()
               for name in ('nodes.csv', 'elements.csv')})
    # A canceled or failed export has no completion manifest and cannot be
    # confused with a completed report. Partial CSV evidence remains on disk.
    pending = folder/'envelope.pending.json'
    pending.write_text(json.dumps(manifest, indent=2, allow_nan=False), encoding='utf-8')
    checkpoint()
    pending.replace(folder/'envelope.json')
    return folder
