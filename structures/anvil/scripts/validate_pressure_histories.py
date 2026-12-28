"""Native source-bound history checks against a verified small pressure patch.

Example: python validate_pressure_histories.py SOURCE_ONE_WAY_FOLDER --output runs
Use the same flat isotropic pressure-patch fixture as the WHISPER/ANVIL handoff
acceptance. This is software validation, not a modal convergence qualification.
"""
import argparse
import json
from pathlib import Path
import numpy as np

from anvil.pressure_history import preview_pressure_history, run_pressure_history, read_pressure_history


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--calculix')
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    records, dynamics = [], []
    for label, settings in [('nonlinear', dict(analysis='nonlinear')),
            ('dynamic', dict(analysis='forced', load_factors=[0,.5,1,.5,0,0,0,0,0])),
            ('dynamic-double', dict(analysis='forced', force_scale=2, load_factors=[0,.5,1,.5,0,0,0,0,0]))]:
        preview = preview_pressure_history(args.source, settings)
        path = run_pressure_history(args.source, settings, args.output/label,
            expected_source_sha256=preview['source_evidence_sha256'], executable=args.calculix)
        loaded = read_pressure_history(path)
        result = loaded['native']['result']
        record = dict(label=label, directory=str(path), passed=True, frames=len(result['frames']),
            source_evidence_sha256=preview['source_evidence_sha256'],
            maximum_displacement_m=float(np.max(np.linalg.norm([f['displacement_m'] for f in result['frames']], axis=2))))
        if label == 'nonlinear':
            linear = np.asarray(loaded['source']['result']['displacement_m'])
            actual = np.asarray(result['frames'][-1]['displacement_m'])
            relative = float(np.max(abs(actual-linear))/np.max(abs(linear)))
            if relative > .001: raise ValueError('Small-load nonlinear/linear pressure-patch comparison exceeded 0.1%.')
            record['small_load_linear_relative'] = relative
        else:
            dynamics.append(result)
            record['maximum_frame_checks'] = {key: max(f['checks'][key] for f in result['frames'])
                                             for key in result['frames'][0]['checks']}
        records.append(record)
    scaling = {}
    for field in ('displacement_m', 'velocity_m_s', 'ip_stress_pa'):
        a = np.asarray([f[field] for f in dynamics[0]['frames']])
        b = np.asarray([f[field] for f in dynamics[1]['frames']])
        relative = float(np.max(abs(b-2*a))/max(float(np.max(abs(2*a))), 1e-30))
        if relative > 2e-4: raise ValueError('Native pressure-history doubling failed: '+field)
        scaling[field] = relative
    report = dict(passed=True, runs=records, force_doubling_relative=scaling,
        scope='Steady pressure-patch dead-load adapter; existing native checks, not transient CFD or mode/time/mesh convergence.')
    (args.output/'pressure-history-acceptance.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps(report, indent=2))


if __name__ == '__main__': main()
