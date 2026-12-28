"""Create an explicitly unqualified, synthetic strength demonstration archive.

    python structures/anvil/examples/strength_section_demo.py --output demo-runs

The numbers verify a workflow and are not allowables for any real material.
Open the emitted strength folder with the Strength assessment tool.
"""
import argparse
from pathlib import Path

from anvil.composite_laminates import LaminateRequest
from anvil.composite_laminate_archives import save_laminate_run
from anvil.strength_models import StrengthRequest, request_template
from anvil.strength_sources import read_strength_source
from anvil.strength_archives import save_strength_run, export_strength_csv


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    output = parser.parse_args().output
    section = LaminateRequest(name='Synthetic bending section for strength workflow',
        materials={'demonstration': dict(name='Synthetic ply; not an engineering material',
            source='Illustrative elastic constants; no qualification',
            e1_pa=135e9, e2_pa=10e9, g12_pa=5e9, nu12=.3)},
        plies=[dict(material='demonstration', thickness_m=.001, angle_deg=0)],
        membrane_n_per_m=(1000., -200., 100.), moment_n=(.1, 0., 0.))
    source_path = save_laminate_run(section, output/'section')
    source = read_strength_source('laminate_section', source_path)
    request = request_template(source)
    environment = dict(temperature_k=293.15, condition='Dry synthetic example, no material applicability')
    request.update(name='Synthetic strength workflow demonstration', environment=environment, load_factor=1.5)
    request['cards']['demonstration'].update(environment=environment,
        source='Invented demonstration values for software verification only', revision='example-1',
        qualification='unqualified', qualification_basis='No evidence supports use in engineering design',
        values_pa=dict(tension_1=100e6, compression_1=80e6, tension_2=40e6,
                       compression_2=60e6, shear_12=25e6))
    archive = save_strength_run(StrengthRequest.model_validate(request), source_path, output/'strength')
    export_strength_csv(archive, output/'strength-governing.csv')
    print(archive)


if __name__ == '__main__': main()
