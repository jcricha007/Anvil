"""Bundled CAD identity and startup geometry without a meshing job."""
from anvil.aircraft_presets import is_vulcan, vulcan_preview, write_vulcan


def test_bundled_vulcan_cad_matches_preview(tmp_path):
    source = write_vulcan(tmp_path)
    assert is_vulcan(source)
    assert source.read_bytes().startswith(b'ISO-10303-21;')
    preview = vulcan_preview()
    assert preview['units'] == 'm'
    assert len(preview['curves']) > 10
    source.write_bytes(b'not the preset')
    assert not is_vulcan(source)
    assert not is_vulcan(tmp_path / 'missing.step')


def test_vulcan_startup_and_project_restore(tmp_path, monkeypatch):
    import pytest
    pytest.importorskip('PySide6')
    pytest.importorskip('pyvistaqt')
    pytest.importorskip('skyfall.suite_native')
    monkeypatch.setenv('QT_QPA_PLATFORM', 'offscreen')
    from PySide6 import QtWidgets as Q
    from anvil.solid_qt_ui import SolidWorkbench
    from skyfall.suite_native import capture_anvil, restore_anvil, receive_geometry
    qt = Q.QApplication.instance() or Q.QApplication([])
    jobs = []
    monkeypatch.setattr(SolidWorkbench, 'start_job', lambda *args, **kwargs: jobs.append(args))
    window = SolidWorkbench(hosted=True)
    try:
        qt.processEvents()
        # VTK rendering starts only after the viewport becomes visible.
        assert not window.isVisible()
        assert 'vulcan-preview' not in window.plotter.actors
        assert not jobs
        window.show()
        qt.processEvents()
        assert window.plotter.isVisible()
        assert is_vulcan(window.value('step'))
        assert window.value('shape') == 'step'
        assert window.geometry_request().cad_mesh_profile == 'thin_features'
        assert window.mesh is None and window.surface_preview is None and not window.busy
        assert 'Vulcan' in window.caption.text()
        assert 'vulcan-preview' in window.plotter.actors
        assert not jobs
        window.inputs['cad_mesh_profile'].setCurrentText('Thin features')
        assert window.geometry_request().cad_mesh_profile == 'thin_features'
        saved = capture_anvil(window)
        assert saved['cad'].startswith(b'ISO-10303-21;')
        other = tmp_path / 'other.step'
        other.write_bytes(b'another project CAD')
        receive_geometry(window, 'ANVIL', other, 'a' * 64)
        assert 'vulcan-preview' not in window.plotter.actors
        project = capture_anvil(window)
        restore_anvil(window, saved, tmp_path)
        assert 'vulcan-preview' in window.plotter.actors
        restore_anvil(window, project, tmp_path)
        assert 'vulcan-preview' not in window.plotter.actors
        from pathlib import Path
        assert Path(window.value('step')).read_bytes() == b'another project CAD'
        assert not jobs
    finally:
        window.close()
        qt.processEvents()
