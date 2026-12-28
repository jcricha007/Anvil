"""Real native study acceptance, independent of SolidsPy reference solving."""
import os
from pathlib import Path

import pytest

from anvil.archives import read_run
from anvil.backends.mystran import MystranBackend
from anvil.cases import PlateDefinition
from anvil.io import export_study, export_project_study
from anvil.project_studies import ProjectStudyRequest, run_project_study
from anvil.regions import read_mesh_project
from anvil.studies import StudyRequest, run_mesh_study
from test_mystran_backend import forbid_solidspy

pytestmark = pytest.mark.skipif(not os.environ.get('ANVIL_MYSTRAN_EXECUTABLE'),
    reason='Native study acceptance requires ANVIL_MYSTRAN_EXECUTABLE')


@pytest.mark.parametrize('benchmark', ['tension', 'cantilever', 'l-bracket'])
def test_native_mesh_study_provenance_archive_and_response(tmp_path, monkeypatch, benchmark):
    backend = MystranBackend(diagnostics_root=tmp_path/'native')
    forbid_solidspy(monkeypatch)
    if benchmark == 'l-bracket':
        project = read_mesh_project(Path(__file__).resolve().parents[1]/'examples/l-bracket-mesh-project.json')
        request = ProjectStudyRequest(project=project, backend='mystran', max_levels=4)
        run = run_project_study(request, backend=backend)
        exporter = export_project_study
    else:
        plate = PlateDefinition() if benchmark == 'cantilever' else PlateDefinition(nx=2, ny=1, mode='tension', force_n=1000)
        request = StudyRequest(plate=plate, backend='mystran', max_levels=4 if benchmark == 'cantilever' else 3)
        run = run_mesh_study(request, backend=backend)
        exporter = export_study
    assert run.report.failure is None, run.report.failure
    assert len(run.results) == request.max_levels
    assert run.report.stop_reason == ('level_limit' if benchmark == 'l-bracket' else 'tolerance_met')
    assert {row.backend for row in run.report.levels} == {'mystran'}
    assert {row.backend_version for row in run.report.levels} == {'19.0.0'}
    if benchmark == 'cantilever':
        assert run.report.levels[-1].elements == 18432
    if benchmark == 'tension':
        plate = request.plate
        expected = plate.force_n*plate.length_m/(plate.young_modulus_pa*plate.height_m*plate.thickness_m)
        assert all(row.tip_displacement_m == pytest.approx(expected, rel=2e-5) for row in run.report.levels)
    folder = exporter(run, tmp_path/'archive')
    import json
    for entry in json.loads((folder/'levels.json').read_text(encoding='utf-8')):
        restored = read_run(folder/entry['directory'])
        assert restored.result.backend == 'mystran'
        assert (restored.mesh_project is not None) == (benchmark == 'l-bracket')
