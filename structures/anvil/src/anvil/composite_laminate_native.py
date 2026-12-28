"""Optional native orthotropic membrane benchmark, not a layered-shell adapter."""
import argparse
from hashlib import sha256
from math import cos, sin, radians
from pathlib import Path
import re
import tempfile

import numpy as np

from .composite_laminates import LaminateRequest, analyze_laminate, canonical
from .mystran_native import _execute


def run_membrane_benchmark(executable, output):
    binary = Path(executable).resolve(strict=True)
    output = Path(output); output.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix='laminate-native-', dir=output))
    _execute([str(binary), '-v'], root, 20, 'version', solver_name='CalculiX', allowed_exit_codes=(0, 201))
    version = (root/'version.stdout.log').read_text(errors='replace')
    if not re.search(r'\b2\.23\b', version): raise ValueError('Native laminate benchmark requires CalculiX 2.23.')
    points = np.array([[0,0,0],[1,0,0],[1,1,0],[0,1,0],[0,0,.001],[1,0,.001],[1,1,.001],[0,1,.001]], float)
    # Explicit fixture out-of-plane constants: E3=4GPa, nu13=nu23=0,
    # G13=G23=2.8GPa. These are not inferred production material properties.
    material = dict(name='Reference ply', source='MIT Roylance Example 1 constants',
                    e1_pa=82e9, e2_pa=4e9, g12_pa=2.8e9, nu12=.25)
    sigma = np.array([[1e6, .1e6, 0], [.1e6, .2e6, 0], [0,0,0]])
    loads = np.zeros((8,3))
    for ids, normal in [([0,3,4,7],[-1,0,0]), ([1,2,5,6],[1,0,0]),
                        ([0,1,4,5],[0,-1,0]), ([2,3,6,7],[0,1,0])]:
        loads[ids] += (sigma @ normal)*.001/4
    results = []
    for angle in (0, 30, 90):
        directory = root/f'angle-{angle}'; directory.mkdir()
        m, n = cos(radians(angle)), sin(radians(angle))
        m, n = (0. if abs(value) < 1e-14 else value for value in (m, n))
        deck = ['*HEADING', 'ANVIL orthotropic membrane reference', '*NODE,NSET=ALLN']
        deck += [f'{i+1},'+','.join(format(v,'.16g') for v in xyz) for i,xyz in enumerate(points)]
        deck += ['*ELEMENT,TYPE=C3D8,ELSET=BODY', '1,1,2,3,4,5,6,7,8',
            '*MATERIAL,NAME=ORTHOTROPIC', '*ELASTIC,TYPE=ENGINEERING CONSTANTS',
            '82e9,4e9,4e9,.25,0,0,2.8e9,2.8e9', '2.8e9',
            '*ORIENTATION,NAME=PLY,SYSTEM=RECTANGULAR', f'{m:.12g},{n:.12g},0,{-n:.12g},{m:.12g},0',
            '*SOLID SECTION,ELSET=BODY,MATERIAL=ORTHOTROPIC,ORIENTATION=PLY',
            '*BOUNDARY', '1,1,3', '2,2,3', '4,3,3', '*STEP', '*STATIC', '*CLOAD']
        deck += [f'{i+1},{j+1},{value:.16g}' for i,row in enumerate(loads) for j,value in enumerate(row) if value]
        deck += ['*NODE PRINT,NSET=ALLN,GLOBAL=YES', 'U', '*EL PRINT,ELSET=BODY,GLOBAL=YES', 'S', '*END STEP']
        (directory/'model.inp').write_text('\n'.join(deck)+'\n', encoding='ascii')
        _execute([str(binary), 'model'], directory, 60, 'solve', solver_name='CalculiX')
        text = (directory/'model.dat').read_text()
        displacement, stress, section = [], [], None
        for line in text.splitlines():
            if 'displacements (' in line: section = 'u'; continue
            if 'stresses (' in line: section = 's'; continue
            words = line.split()
            if section == 'u' and len(words) == 4 and words[0].isdigit():
                displacement.append([float(v) for v in words[1:]])
            if section == 's' and len(words) == 8 and words[0].isdigit() and words[1].isdigit():
                stress.append([float(v) for v in words[2:]])
        if len(displacement) != 8 or len(stress) != 8:
            raise ValueError('Native orthotropic output has unexpected node/integration-point counts.')
        displacement = np.asarray(displacement); stress = np.asarray(stress)
        fit, *_ = np.linalg.lstsq(np.c_[np.ones(8), points], displacement, rcond=None)
        gradient = fit[1:].T
        strain = np.array([gradient[0,0], gradient[1,1], gradient[0,1]+gradient[1,0]])
        request = LaminateRequest(materials={'p':material},
            plies=[dict(material='p', angle_deg=angle, thickness_m=.001)],
            membrane_n_per_m=(1000, 200, 100))
        result = analyze_laminate(request)
        expected = np.asarray(result['midplane_strain'])
        error = float(np.max(abs(strain-expected)))/float(np.max(abs(expected)))
        stress_error = float(np.max(abs(stress-np.array([1e6,.2e6,0,.1e6,0,0]))))/1e6
        affine_error = float(np.max(abs(np.c_[np.ones(8),points]@fit-displacement)))/max(float(np.max(abs(displacement))),1e-300)
        if not all(np.isfinite(v) and v <= 1e-5 for v in (error, stress_error, affine_error)):
            raise ValueError(f'Native laminate membrane check failed at {angle} deg: {error}, {stress_error}, {affine_error}')
        (directory/'request.json').write_bytes(canonical(request.model_dump(mode='json')))
        (directory/'section-result.json').write_bytes(canonical(result))
        results.append(dict(angle_deg=angle, native_strain=strain.tolist(), section_strain=expected.tolist(),
            strain_error_relative=error, stress_error_relative=stress_error, affine_error_relative=affine_error))
    report = dict(passed=True, native_solver_executed=True, version='2.23',
        executable_sha256=sha256(binary.read_bytes()).hexdigest(), tolerance_relative=1e-5, cases=results,
        scope='Single orthotropic C3D8 homogeneous membrane at 0/30/90 degrees. No layered-shell or bending qualification.',
        files={str(p.relative_to(root)).replace('\\','/'):sha256(p.read_bytes()).hexdigest() for p in root.rglob('*') if p.is_file()})
    (root/'acceptance.json').write_bytes(canonical(report))
    return root


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--calculix', required=True); parser.add_argument('--output', type=Path, required=True)
    arguments = parser.parse_args()
    print(run_membrane_benchmark(arguments.calculix, arguments.output))
