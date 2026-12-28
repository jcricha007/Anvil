import pytest
from anvil.calculix import _frd_topology
from anvil.models import SolveError


def topology(count):
    rows = [f'    3C {count:12d} 1']
    for eid in range(1, count+1):
        rows += [f' -1{eid:10d}{6:5d}{0:5d}{1:5d}',
                 ' -2'+''.join(f'{n:10d}' for n in range(135700,135710))]
    return '\n'.join(rows+[' -3'])


def test_long_ids_are_not_truncated_at_10000():
    ids, kinds, connectivity = _frd_topology(topology(10002))
    assert ids[-3:] == [10000,10001,10002]
    assert set(kinds) == {6}
    assert connectivity[-1] == list(range(135700,135710))


@pytest.mark.parametrize('change', ['short', 'duplicate', 'missing', 'truncated', 'wrong_type', 'excess'])
def test_malformed_topology_fails_closed(change):
    value = topology(2)
    if change == 'short': value = value.replace('3C            2 1', '3C            2 0')
    if change == 'duplicate': value = value.replace(' -1         2', ' -1         1')
    if change == 'missing': value = value.replace(' -3', '')
    if change == 'truncated': value = value.replace('    135709', '')
    if change == 'wrong_type': value = value.replace('    6    0', '    4    0')
    if change == 'excess': value = value.replace('3C            2 1', '3C        75001 1')
    with pytest.raises(SolveError): _frd_topology(value)
