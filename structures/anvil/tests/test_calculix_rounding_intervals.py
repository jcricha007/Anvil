import copy
from pathlib import Path
import numpy as np
import pytest
from anvil.calculix import _dat_displacement_roundoff, read_native_solid
from anvil.solids import SolidCase
from anvil.solid_results import solid_result
from anvil.models import SolveError

FIXTURE = Path(__file__).parent/'fixtures/solid_native'


def fixture():
    case = SolidCase.model_validate_json((FIXTURE/'request.json').read_bytes())
    case.mesh.provenance['displacement_verification'] = 'calculix-dat-rounding-intervals'
    return case, read_native_solid(case, FIXTURE/'native')


@pytest.mark.parametrize('token,bound', [('1.234567E-03', 5e-10), ('-9.999999D+02', 5e-5), ('0.000000E+00', 0)])
def test_rounding_interval_comes_from_printed_decimal_unit(token, bound):
    assert _dat_displacement_roundoff(token) == pytest.approx(bound)


@pytest.mark.parametrize('token', ['1.23E-03', 'nan', '1.234567', '1.234567E999'])
def test_unsupported_precision_is_rejected(token):
    with pytest.raises((SolveError, OverflowError)): _dat_displacement_roundoff(token)


def test_native_fixture_stays_checked_and_raw_discrepancy_is_visible():
    case, raw = fixture(); result = solid_result(case, raw)
    assert result['passed'], result['checks']
    assert result['precision_diagnostics']['kinematic_raw_relative'] >= result['checks']['kinematic_relative']
    altered = copy.deepcopy(raw); altered['displacement_roundoff_m'][1][0] *= 100
    with pytest.raises(SolveError, match='rounding intervals'): solid_result(case, altered)


def test_rigid_offset_rounding_is_accounted_for_without_hiding_other_failures():
    case, raw = fixture()
    exact = np.asarray(raw['displacement_m'])+10.
    tokens = [[format(v, '.6E') for v in row] for row in exact]
    raw['displacement_m'] = [[float(v) for v in row] for row in tokens]
    raw['displacement_roundoff_m'] = [[_dat_displacement_roundoff(v) for v in row] for row in tokens]
    result = solid_result(case, raw)
    assert result['precision_diagnostics']['kinematic_raw_relative'] > 1e-8
    assert result['checks']['kinematic_relative'] < result['precision_diagnostics']['kinematic_raw_relative']/100
    assert not result['passed']  # The deliberately moved supports still fail.
    raw['ip_strain_tensor'][0][0][0] += .01
    assert solid_result(case, raw)['checks']['kinematic_relative'] > 2e-4
