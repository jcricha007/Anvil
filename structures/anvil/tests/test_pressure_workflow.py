import threading
import numpy as np
import pytest

from anvil.pressure_workflow import prepare_case, solve_preview, preview_pressure, ALL_EXTERIOR
from anvil.curved_transfer import map_curved_pressure
from test_curved_transfer import curved_case


def test_study_is_unloaded_and_does_not_mutate_active_model():
    _, case = curved_case(); original = case.model_dump(mode='json')
    study = prepare_case(case.mesh, material=case.material, existing_supports=case.supports)
    assert study.forces == study.surface_loads == []
    assert ALL_EXTERIOR in study.mesh.face_regions
    assert case.model_dump(mode='json') == original
    with pytest.raises(ValueError, match='support|length'):
        prepare_case(case.mesh, material=case.material)


@pytest.mark.parametrize('change', ['material', 'support', 'region', 'options'])
def test_stale_preview_never_calls_native_solver(tmp_path, monkeypatch, change):
    import anvil.pressure_workflow as workflow
    packet, case = curved_case(); options = {'max_distance_m': .001}
    _, audit = map_curved_pressure(packet, case, 'skin', options)
    preview = dict(bundle=str(tmp_path/'missing'), audit=audit)
    region = 'skin'
    if change == 'material': case.material.young_modulus_pa *= 2
    if change == 'support': case.supports.pop()
    if change == 'region': region = 'other'
    if change == 'options': options['max_distance_m'] = .002
    monkeypatch.setattr(workflow, 'run_one_way', lambda *a, **k: pytest.fail('Stale study launched a solver'))
    with pytest.raises(ValueError, match='changed since preview'):
        solve_preview(preview, case, region, options, tmp_path)


def test_pressure_identity_is_forwarded_to_native_launch(tmp_path, monkeypatch):
    import anvil.pressure_workflow as workflow
    packet, case = curved_case(); options = {'max_distance_m': .001}
    _, audit = map_curved_pressure(packet, case, 'skin', options)
    captured = {}
    def run(*a, **k): captured.update(k); return tmp_path/'archive'
    monkeypatch.setattr(workflow, 'run_one_way', run)
    monkeypatch.setattr(workflow, 'read_one_way_run', lambda p, **kwargs: p)
    solve_preview(dict(bundle=str(tmp_path), audit=audit), case, 'skin', options, tmp_path)
    assert captured['expected_pressure_sha256'] == audit['pressure_sha256']
    assert captured['expected_case_sha256'] == audit['source_case_sha256']
    assert captured['mapping_options'] == audit['mapping_options']


def test_canceled_preview_does_not_create_outputs(tmp_path):
    _, case = curved_case(); event = threading.Event(); event.set()
    with pytest.raises(InterruptedError):
        preview_pressure(tmp_path/'absent', case, 'skin', tmp_path/'output', marker='aircraft',
                         reference_pressure_pa=101325, mapping_options={'max_distance_m': .001}, cancel_event=event)
    assert not (tmp_path/'output').exists()


@pytest.mark.parametrize('failure', ['export', 'mapping', 'cancel'])
def test_failed_owned_preview_removes_only_private_capture(tmp_path, monkeypatch, failure):
    import anvil.pressure_workflow as workflow
    import whisper.pressure_exchange as exchange
    packet, case = curved_case(); output = tmp_path/'output'; output.mkdir()
    existing = output/'cfd-preview-existing'; existing.mkdir()
    (existing/'owner.txt').write_text('pre-existing')
    unrelated = output/'unrelated.txt'; unrelated.write_text('keep')
    event = threading.Event()

    def export(source, bundle, **kwargs):
        bundle.mkdir(parents=True)
        (bundle/'partial.txt').write_text('private partial')
        if failure == 'export':
            raise RuntimeError('export failed')
        return packet

    def mapping(packet, case, region, *, mapping_options, checkpoint):
        if failure == 'cancel':
            event.set(); checkpoint()
        raise RuntimeError('mapping failed')

    monkeypatch.setattr(exchange, 'export_pressure', export)
    monkeypatch.setattr(workflow, 'map_pressure', mapping)
    expected = InterruptedError if failure == 'cancel' else RuntimeError
    with pytest.raises(expected):
        preview_pressure(tmp_path/'native-source', case, 'skin', output, marker='aircraft',
                         reference_pressure_pa=101325, mapping_options={'max_distance_m': .001},
                         cancel_event=event)
    assert output.is_dir()
    assert list(output.glob('cfd-preview-*')) == [existing]
    assert (existing/'owner.txt').read_text() == 'pre-existing'
    assert unrelated.read_text() == 'keep'


def test_cleanup_error_preserves_original_preview_failure_and_note(tmp_path, monkeypatch):
    import anvil.pressure_workflow as workflow
    import whisper.pressure_exchange as exchange
    packet, case = curved_case(); output = tmp_path/'output'; owned = []

    def export(source, bundle, **kwargs):
        bundle.mkdir(parents=True); owned.append(bundle.parent)
        (bundle/'partial.txt').write_text('private partial')
        return packet

    monkeypatch.setattr(exchange, 'export_pressure', export)
    monkeypatch.setattr(workflow, 'map_pressure',
                        lambda *args, **kwargs: (_ for _ in ()).throw(ValueError('original mapping failure')))
    monkeypatch.setattr(workflow.shutil, 'rmtree',
                        lambda path: (_ for _ in ()).throw(OSError('cleanup refused')))
    with pytest.raises(ValueError, match='original mapping failure') as error:
        preview_pressure(tmp_path/'native-source', case, 'skin', output, marker='aircraft',
                         reference_pressure_pa=101325,
                         mapping_options={'max_distance_m': .001})
    assert owned[0].is_dir()
    assert error.value.__notes__ == [
        f'Could not remove incomplete private preview {owned[0]}: cleanup refused']


def test_cancel_after_successful_mapping_removes_private_capture_only(tmp_path, monkeypatch):
    import anvil.pressure_workflow as workflow
    import whisper.pressure_exchange as exchange
    packet, case = curved_case(); output = tmp_path/'output'; output.mkdir()
    existing = output/'cfd-preview-existing'; existing.mkdir()
    unrelated = output/'unrelated.txt'; unrelated.write_text('keep')
    event = threading.Event()

    def export(source, bundle, **kwargs):
        bundle.mkdir(parents=True)
        (bundle/'complete.txt').write_text('mapped')
        return packet

    def mapping(packet, case, region, **kwargs):
        event.set()
        return case, {'region': region}

    monkeypatch.setattr(exchange, 'export_pressure', export)
    monkeypatch.setattr(workflow, 'map_pressure', mapping)
    with pytest.raises(InterruptedError, match='preview canceled'):
        preview_pressure(tmp_path/'native-source', case, 'skin', output, marker='aircraft',
                         reference_pressure_pa=101325,
                         mapping_options={'max_distance_m': .001}, cancel_event=event)
    assert list(output.glob('cfd-preview-*')) == [existing]
    assert existing.is_dir() and unrelated.read_text() == 'keep'


def test_successful_owned_preview_is_retained(tmp_path, monkeypatch):
    import anvil.pressure_workflow as workflow
    import whisper.pressure_exchange as exchange
    packet, case = curved_case(); output = tmp_path/'output'

    def export(source, bundle, **kwargs):
        bundle.mkdir(parents=True)
        (bundle/'evidence.txt').write_text('retained')
        return packet

    monkeypatch.setattr(exchange, 'export_pressure', export)
    monkeypatch.setattr(workflow, 'map_pressure',
                        lambda packet, case, region, **kwargs: (case, {'region': region}))
    preview = preview_pressure(tmp_path/'native-source', case, 'skin', output, marker='aircraft',
                               reference_pressure_pa=101325,
                               mapping_options={'max_distance_m': .001})
    bundle = workflow.Path(preview['bundle'])
    assert bundle.parent.parent == output.resolve()
    assert (bundle/'evidence.txt').read_text() == 'retained'


def test_failed_supplied_bundle_is_never_deleted(tmp_path, monkeypatch):
    import anvil.pressure_workflow as workflow
    import whisper.pressure_exchange as exchange
    packet, case = curved_case(); bundle = tmp_path/'supplied'; bundle.mkdir()
    (bundle/'pressure.json').write_text('{}'); (bundle/'owner.txt').write_text('keep')
    monkeypatch.setattr(exchange, 'inspect_pressure', lambda *args, **kwargs: packet)
    monkeypatch.setattr(workflow, 'map_pressure',
                        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError('mapping failed')))
    with pytest.raises(RuntimeError):
        preview_pressure(bundle, case, 'skin', tmp_path/'output', marker='unused',
                         reference_pressure_pa=0, mapping_options={'max_distance_m': .001})
    assert (bundle/'pressure.json').is_file()
    assert (bundle/'owner.txt').read_text() == 'keep'
    assert not (tmp_path/'output').exists()


def test_cancel_during_final_result_replay_retains_verified_archive(tmp_path, monkeypatch):
    import anvil.pressure_workflow as workflow
    packet, case = curved_case(); options = {'max_distance_m': .001}
    _, audit = map_curved_pressure(packet, case, 'skin', options)
    archive = tmp_path/'verified-archive'; archive.mkdir(); marker = archive/'retained.txt'
    marker.write_text('verified')
    event = threading.Event()

    def run(*args, **kwargs):
        event.set()
        return archive

    def replay(directory, *, checkpoint):
        checkpoint()
        pytest.fail('Canceled replay continued')

    monkeypatch.setattr(workflow, 'run_one_way', run)
    monkeypatch.setattr(workflow, 'read_one_way_run', replay)
    with pytest.raises(InterruptedError):
        solve_preview(dict(bundle=str(tmp_path), audit=audit), case, 'skin', options,
                      tmp_path/'output', cancel_event=event)
    assert marker.read_text() == 'verified'


def test_pressure_scene_uses_gauge_pa_and_reference_coordinates():
    pytest.importorskip('pyvista')
    from anvil.pressure_workflow import pressure_grid
    packet, _ = curved_case(); grid = pressure_grid(packet)
    np.testing.assert_allclose(grid.points, packet['points_m'])
    np.testing.assert_allclose(grid['Gauge pressure Pa'], np.array(packet['absolute_pressure_pa'])-100000)


def test_qt_pressure_workflow(tmp_path):
    import os, subprocess, sys
    from pathlib import Path
    pytest.importorskip('PySide6'); pytest.importorskip('pyvistaqt')
    helper = Path(__file__).with_name('qt_pressure_acceptance.py')
    # Preserve native diagnostics even if Qt exits before the helper finishes.
    log = tmp_path/'pressure-ui.log'
    with log.open('wb') as output:
        result = subprocess.run([sys.executable, '-X', 'faulthandler', '-u', str(helper), str(tmp_path)],
                                env=dict(os.environ, QT_QPA_PLATFORM='windows' if sys.platform == 'win32' else 'offscreen'),
                                stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT, timeout=90)
    assert result.returncode == 0, log.read_text(encoding='utf8', errors='replace')
    for name in ('pressure-ui.png', 'pressure-surface.png'):
        assert (tmp_path/name).stat().st_size > 0
    assert (tmp_path/'pressure-ui-passed.txt').read_text() == 'passed'
