"""Scaling contract tests; manufactured records are not solver qualification."""
import json
from types import SimpleNamespace

import pytest
from test_pressure_exchange import source, MESH
from whisper.pressure_exchange import native_pressure_scale, pressure_from_run
from whisper.preparation import ExternalFlowRecipe, prepare_3d, verify_prepared
from whisper.workbench.cfd_run import update_config, parse_config
from anvil.vulcan_pipeline import flow_case, VulcanStudy


@pytest.mark.parametrize('conservative', [False, True])
def test_native_nondimensional_state_is_converted_to_pascals(tmp_path, monkeypatch, conservative):
    run = source(tmp_path)
    cfg = run/'inputs/case.cfg'
    cfg.write_text(update_config(cfg.read_text(), dict(REF_DIMENSIONALIZATION='FREESTREAM_PRESS_EQ_ONE',
                   FREESTREAM_PRESSURE='101325', INIT_OPTION='TD_CONDITIONS', FLUID_MODEL='IDEAL_GAS')))
    if conservative:
        header = 'PointID,x,y,z,Density,Momentum_x,Momentum_y,Momentum_z,Energy'
        fields = '1,.1,0,0,2.505'
    else:
        header = 'PointID,x,y,z,Pressure'; fields = '1'
    (run/'native_case/surface_flow.csv').write_text(header+'\n'+
        '\n'.join(f'{i},{x},{y},0,{fields}' for i, x, y in [(0,0,0), (1,1,0), (2,0,1)])+'\n')
    # Isolate conversion from the separately tested source-integrity gate.
    monkeypatch.setattr('whisper.pressure_exchange.assess_su2_run', lambda *_: SimpleNamespace(quality_gates=[]))
    packet = pressure_from_run(run, 'interface', 100325)
    assert packet['absolute_pressure_pa'] == pytest.approx([101325]*3)
    assert packet['native_pressure_scale_pa'] == 101325
    assert packet['native_dimensionalization'] == 'FREESTREAM_PRESS_EQ_ONE'


@pytest.mark.parametrize('change', [dict(REF_DIMENSIONALIZATION='FREESTREAM_VEL_EQ_ONE'),
    dict(FREESTREAM_PRESSURE='90000'), dict(FREESTREAM_PRESSURE='nan'),
    dict(INIT_OPTION='REYNOLDS'), dict(FLUID_MODEL='VAN_DER_WAALS')])
def test_unknown_or_unbound_scaling_is_rejected(change):
    cfg = dict(REF_DIMENSIONALIZATION='FREESTREAM_PRESS_EQ_ONE', FREESTREAM_PRESSURE='101325',
               INIT_OPTION='TD_CONDITIONS', FLUID_MODEL='IDEAL_GAS')
    cfg.update(change)
    with pytest.raises(ValueError): native_pressure_scale(cfg, 101325)
    assert native_pressure_scale({'REF_DIMENSIONALIZATION': 'DIMENSIONAL'}, 101325) == 1


@pytest.mark.parametrize('mode,order', [('DIMENSIONAL', 2), ('FREESTREAM_PRESS_EQ_ONE', 1)])
def test_numerical_recipe_replays_and_rejects_rehashed_edits(tmp_path, mode, order):
    mesh = tmp_path/'mesh.su2'; mesh.write_bytes(MESH.replace(b'interface', b'aircraft').replace(b'outer', b'farfield'))
    case = flow_case(mesh, VulcanStudy()); case.geometry.uri = 'mesh.su2'
    (tmp_path/'case.json').write_text(case.model_dump_json())
    recipe = ExternalFlowRecipe(walls=['aircraft'], farfield=['farfield'], dimensionalization=mode, spatial_order=order)
    root = prepare_3d(tmp_path/'case.json', recipe, tmp_path/'prepared')
    assert verify_prepared(root)['aerodynamic_validation'] == 'not_assessed'
    cfg = parse_config((root/'native/case.cfg').read_text())
    assert cfg['REF_DIMENSIONALIZATION'] == mode
    assert cfg['MUSCL_FLOW'] == ('YES' if order == 2 else 'NO')
    # Old recipes omit the new options: their generated config remains identical.
    if mode == 'DIMENSIONAL':
        old = recipe.model_dump(mode='json'); old.pop('dimensionalization'); old.pop('spatial_order')
        assert ExternalFlowRecipe.model_validate(old) == recipe
    from hashlib import sha256
    path = root/'native/case.cfg'; path.write_text(path.read_text().replace('CFL_NUMBER= 3', 'CFL_NUMBER= 10'))
    receipt = json.loads((root/'receipt.json').read_text()); receipt['files']['native/case.cfg'] = sha256(path.read_bytes()).hexdigest()
    (root/'receipt.json').write_text(json.dumps(receipt))
    with pytest.raises(ValueError, match='replay'): verify_prepared(root)
