from hashlib import sha256
import json
from pathlib import Path

import pytest
from anvil.coreweave_sandwich import validate

ROOT = Path(__file__).resolve().parents[3]/'software/coreweave'
CARD = (ROOT/'examples/sandwich_core_demo.json').read_bytes()
RAW = (ROOT/'examples/sandwich_strip_demo.json').read_bytes()


@pytest.fixture(autouse=True)
def coreweave(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT))


@pytest.mark.parametrize('theta,g', [(0,180e6),(90,105e6)])
@pytest.mark.parametrize('t',[.008,.012])
def test_bonded_strip(theta,g,t):
    study = json.loads(RAW)
    study['core'].update(thickness_mm=t*1000, ribbon_angle_deg=theta)
    result = validate(json.dumps(study).encode(),CARD,280,100,1e5,'perfect')
    ei = 2*125e9*.04*(.002**3/12+.002*(t/2+.001)**2)
    assert result['displacement_mm']['bending'] == pytest.approx(1000*100*.28**3/(48*ei))
    assert result['displacement_mm']['shear'] == pytest.approx(1000*100*.28/(4*g*t*.04))
    assert result['core_shortening_mm'] == pytest.approx(1000*t*1e5/450e6)
    assert result['platen_normal_pa'] == pytest.approx([-1e5,1e5])
    assert result['left_half_shear_pa'] == pytest.approx([50/(t*.04),-50/(t*.04)])
    assert result['refinement_relative'][-1] < .0003


@pytest.mark.parametrize('key',['compression_modulus_t_mpa','shear_modulus_lt_mpa','shear_modulus_wt_mpa'])
def test_no_defaults(key):
    card = json.loads(CARD)
    del card['properties'][key]
    raw = json.dumps(card).encode()
    study = json.loads(RAW)
    study['core']['sha256'] = sha256(raw).hexdigest()
    with pytest.raises(ValueError,match='compression|shear'):
        validate(json.dumps(study).encode(),raw,280,100,1e5,'perfect')


def test_interface_and_strain_limits():
    with pytest.raises(ValueError,match='bonding'):
        validate(RAW,CARD,280,100,1e5,None)
    with pytest.raises(ValueError,match='compression'):
        validate(RAW,CARD,280,100,1e7,'perfect')
