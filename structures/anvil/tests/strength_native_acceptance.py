"""Exercise source adapters against independently checked retained native archives.

The 100 MPa cards are explicitly synthetic test data, never design allowables.
Run after the corresponding native C3D10/S8/C3D20 acceptance suite.
"""
import argparse
import json
from pathlib import Path

import numpy as np

from anvil.strength_models import StrengthRequest, request_template
from anvil.strength_sources import read_strength_source
from anvil.strength_archives import save_strength_run, read_strength_run, export_strength_csv


def verify(kind, directory, output):
    source = read_strength_source(kind, directory)
    data = request_template(source)
    environment = dict(temperature_k=293.15, condition='Synthetic verification only; no design applicability')
    data.update(environment=environment, load_factor=1.5)
    for card in data['cards'].values():
        card.update(environment=environment, source='Synthetic 100 MPa native adapter test fixture',
            revision='verification-1', qualification='unqualified',
            qualification_basis='No material testing, supplier evidence or qualification claimed')
        card['values_pa'] = {key: 100e6 for key in card['values_pa']}
    request = StrengthRequest.model_validate(data)
    archive = save_strength_run(request, directory, output)
    loaded = read_strength_run(archive)
    result = loaded['result']
    assert result['sample_count'] == len(source.stress)
    assert result['source_case_sha256'] == source.case_sha256
    assert result['source_evidence_sha256'] == source.evidence_sha256
    for row in result['criteria']:
        location = row['location']
        assert location['element_one_based'] >= 1 and location['integration_point_one_based'] >= 1
        if row['factored_demand_pa']:
            assert np.isclose(row['reserve_factor']*row['factored_demand_pa'], 100e6)
            assert np.isclose(row['threshold_total_load_factor'], 1.5*row['reserve_factor'])
        if kind == 'airframe_shell': assert 'patch' in location
        if kind == 'layered_composite':
            assert 'ply_one_based' in location and 'axis_1' in location and 'axis_2' in location
    csv_path = export_strength_csv(archive, output/(archive.name+'.csv'))
    return dict(kind=kind, original=str(directory), assessment=str(archive), csv=str(csv_path),
        source_case_sha256=source.case_sha256, source_evidence_sha256=source.evidence_sha256,
        sample_count=result['sample_count'], material_count=result['material_count'],
        governing=result['governing'], synthetic_allowables=True, independent_replay_passed=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', action='append', required=True, help='kind=checked-run-folder (repeatable)')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(); args.output.mkdir(parents=True, exist_ok=True)
    records = []
    for value in args.source:
        kind, directory = value.split('=', 1)
        records.append(verify(kind, Path(directory), args.output))
    report = dict(kind='strength_native_adapter_acceptance', passed=True, records=records)
    path = args.output/'strength-native-acceptance.json'
    path.write_bytes((json.dumps(report, indent=2)+'\n').encode('utf-8'))
    print(path)


if __name__ == '__main__': main()
