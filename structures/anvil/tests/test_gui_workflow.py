"""Real withdrawn Tk workflow tests; run where a desktop display is available."""

import time

import pytest


@pytest.fixture
def workbench(monkeypatch):
    pytest.importorskip("solidspy")
    tk = pytest.importorskip("tkinter")
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("Tk display unavailable; run desktop acceptance on Windows")
    root.withdraw()
    from anvil.gui import AnvilWorkbench, messagebox
    errors = []
    monkeypatch.setattr(messagebox, "showerror", lambda title, message, **_: errors.append((title, message)))
    app = AnvilWorkbench(root)
    assert [app.input_tabs.tab(tab, "text") for tab in app.input_tabs.tabs()] == [
        "Plate builder", "Mesh project", "Mesh study"]
    yield root, app, errors
    root.destroy()


def wait_for_job(root, app):
    deadline = time.monotonic() + 30
    while app.busy and time.monotonic() < deadline:
        root.update()
        time.sleep(0.01)
    root.update()
    assert not app.busy


def test_desktop_study_finest_result_and_both_exports(workbench, monkeypatch, tmp_path):
    from anvil.cases import PlateDefinition
    from anvil.gui import filedialog
    from anvil.io import case_digest
    root, app, errors = workbench
    plate = PlateDefinition(nx=2, ny=1, mode="tension", force_n=1000)
    app.set_case(plate.to_case(), plate=plate)
    app.start_study()
    wait_for_job(root, app)
    assert errors == []
    assert app.study.report.stop_reason == "tolerance_met"
    assert len(app.study_table.get_children()) == 3
    assert app.field.get() == "Mesh study history"
    app.use_finest()
    assert case_digest(app._read_case()) == app.result.case_sha256
    assert app.plate.nx == 8 and app.plate.ny == 4
    assert "Max |ux|" in app.summary.get("1.0", "end")
    for field in ("Displacement X", "Displacement Y", "Von Mises outside support band"):
        app.field.set(field)
        app.redraw()
    monkeypatch.setattr(filedialog, "askdirectory", lambda **_: str(tmp_path))
    app.export()
    app.export_mesh_study()
    assert len(list(tmp_path.glob("*/manifest.json"))) == 2
    assert errors == []


def test_case_replacement_discards_background_study(workbench):
    root, app, errors = workbench
    app.start_study()
    app.set_case(app.case)
    root.update()
    wait_for_job(root, app)
    assert app.study is None and app.result is None and app.plate is None
    assert str(app.export_study_button["state"]) == "disabled"
    assert str(app.study_button["state"]) == "disabled"
    assert errors == []


def test_plain_json_case_does_not_guess_a_refinement_recipe(workbench):
    root, app, errors = workbench
    app.set_case(app.case)
    root.update()
    assert app.plate is None
    assert str(app.study_button["state"]) == "disabled"
    app.solve()
    wait_for_job(root, app)
    assert app.result is not None
    assert errors == []


def test_imported_project_preview_build_solve_export_and_replace(workbench, monkeypatch, tmp_path):
    from pathlib import Path
    from anvil.gui import filedialog
    from anvil.regions import read_mesh_project
    root, app, errors = workbench
    path = Path(__file__).resolve().parents[1]/"examples"/"tension-mesh-project.json"
    app.mesh_panel.load_project(read_mesh_project(path))
    root.update()
    assert app.case is None and app.result is None
    assert str(app.solve_button["state"]) == "disabled"
    app.mesh_panel.build()
    root.update()
    assert app.mesh_project is not None and app.plate is None
    assert str(app.study_button["state"]) == "normal"
    app.solve()
    wait_for_job(root, app)
    assert app.result.max_von_mises_pa == pytest.approx(2e6)
    monkeypatch.setattr(filedialog, "askdirectory", lambda **_: str(tmp_path))
    app.export()
    exported = next(tmp_path.glob("*/mesh-project.json"))
    assert read_mesh_project(exported) == app.mesh_project
    app.set_case(app.case)
    root.update()
    assert app.mesh_project is None and app.result is None
    assert errors == []


def test_mesh_import_and_condition_forms(workbench):
    from pathlib import Path
    root, app, errors = workbench
    panel = app.mesh_panel
    panel.vars["units"].set("mm")
    panel.import_path(Path(__file__).resolve().parents[1]/"examples"/"tension-regions-mm.msh")
    panel.vars["support"].set("edges: left")
    panel.ux.set(True)
    panel.uy.set(False)
    panel.add_support()
    panel.vars["support"].set("nodes: anchor")
    panel.ux.set(False)
    panel.uy.set(True)
    panel.add_support()
    panel.vars["load"].set("right")
    panel.vars["fx"].set("1000")
    panel.vars["fy"].set("0")
    panel.add_load()
    panel.build()
    root.update()
    assert app.case is not None and app.mesh_project is not None
    assert sum(load.fx_n for load in app.case.loads) == pytest.approx(1000)
    panel.vars["region_name"].set("bottom")
    panel.vars["axis"].set("y")
    panel.vars["value"].set("0")
    panel.add_region()
    assert panel.mesh.edge_regions["bottom"] == [(0, 1)]
    panel.assignments.selection_set("edge_forces:0")
    panel.remove_assignment()
    assert panel.setup.edge_forces == []
    # The compiled case remains a snapshot until Build is pressed again.
    assert sum(load.fx_n for load in app.case.loads) == pytest.approx(1000)
    assert errors == []


def test_import_preview_discards_background_result(workbench):
    from pathlib import Path
    from anvil.regions import read_mesh_project
    root, app, errors = workbench
    app.solve()
    project = read_mesh_project(Path(__file__).resolve().parents[1]/"examples"/"tension-mesh-project.json")
    app.mesh_panel.load_project(project)
    wait_for_job(root, app)
    assert app.result is None and app.case is None and app.mesh_project is None
    assert app.mesh_preview is not None
    assert str(app.export_button["state"]) == "disabled"
    assert errors == []


def test_imported_project_study_finest_and_archives(workbench,monkeypatch,tmp_path):
    from pathlib import Path
    from anvil.gui import filedialog
    from anvil.io import case_digest
    from anvil.regions import read_mesh_project
    root,app,errors=workbench
    project=read_mesh_project(Path(__file__).resolve().parents[1]/"examples"/"tension-mesh-project.json")
    app.mesh_panel.load_project(project)
    app.mesh_panel.build()
    root.update()
    app.study_metric.set("Region mean ux")
    app.monitor_edge_region.set("right")
    app.study_levels.set("3")
    app.start_study()
    wait_for_job(root,app)
    assert errors==[]
    assert app.study.report.stop_reason=="tolerance_met"
    assert len(app.study_table.get_children())==3
    assert app.mesh_project.mesh.source is not None
    assert len(app.case.triangles)==4
    app.use_finest()
    root.update()
    assert len(app.case.triangles)==64
    assert app.mesh_panel.mesh==app.mesh_project.mesh
    assert app.result.case_sha256==case_digest(app._read_case())
    monkeypatch.setattr(filedialog,"askdirectory",lambda **_:str(tmp_path))
    app.export()
    app.export_mesh_study()
    assert len(list(tmp_path.glob("*/manifest.json")))==2
    assert len(list(tmp_path.glob("project-study-*/project-study.json")))==1
    assert errors==[]


def test_imported_study_case_replacement_discards_old_job(workbench):
    from pathlib import Path
    from anvil.regions import read_mesh_project
    root,app,errors=workbench
    app.mesh_panel.load_project(read_mesh_project(Path(__file__).resolve().parents[1]/"examples"/"tension-mesh-project.json"))
    app.mesh_panel.build()
    app.start_study()
    app.set_case(app.case)
    root.update()
    wait_for_job(root,app)
    assert app.study is None and app.mesh_project is None and app.result is None
    assert str(app.export_study_button["state"])=="disabled"
    assert errors==[]


def test_restore_exported_run_without_solving(workbench,monkeypatch,tmp_path):
    from pathlib import Path
    from anvil.io import export_run,case_digest
    from anvil.regions import read_mesh_project,build_region_case
    from anvil.service import solve_case
    root,app,errors=workbench
    project=read_mesh_project(Path(__file__).resolve().parents[1]/"examples"/"tension-mesh-project.json")
    case=build_region_case(project);result=solve_case(case)
    folder=export_run(case,result,tmp_path,support_exclusion_distance_m=.025,mesh_project=project)
    def forbidden(*a,**k):raise AssertionError("Opening a run must not solve")
    monkeypatch.setattr("anvil.gui.solve_case",forbidden)
    app.open_run_path(folder)
    root.update()
    assert app.result==result and app.mesh_project==project
    assert app.mesh_panel.project()==project
    assert app.band_distance.get()=="0.025"
    assert case_digest(app._read_case())==result.case_sha256
    assert app.study is None and app.plate is None
    assert str(app.export_button["state"])=="normal"
    assert errors==[]
    app.set_case(app.case)
    root.update()
    assert app.result is None and app.mesh_project is None


def test_project_import_button_preserves_named_conditions(workbench):
    from pathlib import Path
    root,app,errors=workbench
    app.mesh_panel.vars["units"].set("in")
    app.mesh_panel.import_path(Path(__file__).resolve().parents[1]/"examples"/"tension-mesh-project.json")
    root.update()
    assert app.mesh_panel.setup.edge_forces[0].total_fx_n==1000
    assert len(app.mesh_panel.setup.supports)==2
    app.mesh_panel.build()
    root.update()
    assert app.case.nodes[1]==(.5,0)
    assert sum(load.fx_n for load in app.case.loads)==pytest.approx(1000)
    assert errors==[]


def test_mystran_export_uses_current_case_and_needs_no_solve(workbench, monkeypatch, tmp_path):
    import json
    from anvil.gui import filedialog
    from anvil.io import read_case
    root, app, errors = workbench
    app.set_case(app.case)
    root.update()
    assert app.result is None
    monkeypatch.setattr(filedialog, "askdirectory", lambda **_: str(tmp_path))
    app.export_mystran_input()
    folder = next(tmp_path.glob("mystran-*"))
    assert read_case(folder/"case.json") == app._read_case()
    assert (folder/"model.bdf").is_file() and app.result is None
    assert "native solver not run" in app.status.get()
    assert not json.loads((folder/"manifest.json").read_text(encoding="utf-8"))["native_solver_executed"]
    app.busy = True
    app._sync_buttons()
    assert str(app.mystran_button["state"]) == "disabled"
    app.export_mystran_input()
    assert len(list(tmp_path.iterdir())) == 1
    app.busy = False
    app.case = None
    app._sync_buttons()
    root.update()
    app.export_mystran_input()
    assert len(errors) == 1
    assert len(list(tmp_path.iterdir())) == 1


def test_solver_selection_routes_native_result_and_preserves_provenance(workbench, monkeypatch, tmp_path):
    from anvil.cases import rectangular_case
    from anvil.backends.mystran import MystranBackend
    from test_mystran_backend import synthetic_native
    root, app, errors = workbench
    monkeypatch.chdir(tmp_path)
    app.set_case(rectangular_case(nx=1, ny=1, mode='tension', force_n=1000))
    import sys
    synthetic_native(monkeypatch, app.case)
    app.backend.set('mystran')
    app.native_executable.set(sys.executable)
    app._sync_buttons()
    app.solve()
    assert str(app.backend_combo['state']) == 'disabled'
    assert str(app.native_button['state']) == 'disabled'
    wait_for_job(root, app)
    assert errors == []
    assert app.result.backend == 'mystran'
    assert 'Solved · mystran 19.0.0' in app.status.get()
    app.backend.set('solidspy')
    app._sync_buttons()
    app.redraw()
    assert 'Solver: mystran 19.0.0' in app.summary.get('1.0', 'end')
    assert 'SolidsPy' in app.study_button['text']
    assert str(app.native_button['state']) == 'disabled'


def test_selected_native_backend_drives_study_and_finest_result(workbench, monkeypatch, tmp_path):
    import sys
    from anvil.cases import PlateDefinition
    from test_study_backends import fake_study_execution
    root, app, errors = workbench
    monkeypatch.chdir(tmp_path)
    calls = fake_study_execution(monkeypatch)
    plate = PlateDefinition(nx=2, ny=1, mode='tension', force_n=1000)
    app.set_case(plate.to_case(), plate=plate)
    app.backend.set('mystran')
    app.native_executable.set(sys.executable)
    app._sync_buttons()
    assert 'MYSTRAN' in app.study_button['text']
    app.study_levels.set('3')
    app.start_study()
    wait_for_job(root, app)
    assert errors == [] and len(calls) == 3
    assert app.study.report.request.backend == 'mystran'
    # Changing the next-solve selection cannot relabel the completed study.
    app.backend.set('solidspy')
    app._sync_buttons()
    app.redraw()
    assert 'mystran' in app.figure._suptitle.get_text()
    app.use_finest()
    assert app.result.backend == 'mystran'
    assert 'Solver: mystran 19.0.0' in app.summary.get('1.0', 'end')


def test_failed_native_study_keeps_completed_result_and_export(workbench, monkeypatch, tmp_path):
    import sys
    from anvil.cases import PlateDefinition
    from anvil.gui import filedialog
    from test_study_backends import fake_study_execution
    root, app, errors = workbench
    monkeypatch.chdir(tmp_path)
    fake_study_execution(monkeypatch, fail_level=2)
    plate = PlateDefinition(nx=2, ny=1, mode='tension', force_n=1000)
    app.set_case(plate.to_case(), plate=plate)
    app.backend.set('mystran')
    app.native_executable.set(sys.executable)
    app.start_study()
    wait_for_job(root, app)
    assert app.study.report.stop_reason == 'solver_failed'
    assert len(app.study.results) == 1 and len(errors) == 1
    assert 'Diagnostics:' in errors[0][1]
    assert str(app.finest_button['state']) == 'normal'
    monkeypatch.setattr(filedialog, 'askdirectory', lambda **_: str(tmp_path/'archive'))
    app.export_mesh_study()
    assert len(list((tmp_path/'archive').glob('study-*/manifest.json'))) == 1
    app.use_finest()
    assert app.result.backend == 'mystran'


def test_component_contours_probe_deformed_mesh_and_clear_on_case_change(workbench):
    from types import SimpleNamespace
    import numpy as np
    from anvil.cases import rectangular_case
    from anvil.inspection import ELEMENT_COMPONENT_FIELDS
    root, app, errors = workbench
    app.set_case(rectangular_case(nx=2, ny=1, mode='tension', force_n=1000))
    app.solve()
    wait_for_job(root, app)
    for field in ELEMENT_COMPONENT_FIELDS:
        app.field.set(field)
        app.redraw()
    app.scale.set('100')
    app.redraw()
    view = np.asarray(app.case.nodes)+100*np.asarray(app.result.displacement_m)
    point = view[list(app.case.triangles[1])].mean(axis=0)
    app._on_probe_click(SimpleNamespace(inaxes=app.result_axes, button=1, xdata=point[0], ydata=point[1]))
    assert app.probed_element == 1
    text = app.probe_text.get('1.0', 'end')
    assert 'Element 1 (zero-based)' in text and 'γxy (engineering)' in text
    assert 'Solver: solidspy' in text
    assert str(app.clear_probe_button['state']) == 'normal'
    assert any(line.get_label() == 'Element 1' for line in app.result_axes.lines)
    app.clear_probe()
    assert app.probed_element is None
    app.set_case(app.case)
    assert app.probed_element is None and 'Click inside' in app.probe_text.get('1.0', 'end')
    assert errors == []


def test_probe_ignores_colorbar_toolbar_disabled_and_busy_clicks(workbench):
    from types import SimpleNamespace
    import numpy as np
    from anvil.cases import rectangular_case
    root, app, errors = workbench
    app.set_case(rectangular_case(nx=2, ny=1, mode='tension', force_n=1000))
    app.solve()
    wait_for_job(root, app)
    point = (np.asarray(app.case.nodes)+np.asarray(app.result.displacement_m))[list(app.case.triangles[0])].mean(axis=0)
    def event(axis=None):
        return SimpleNamespace(inaxes=axis or app.result_axes, button=1, xdata=point[0], ydata=point[1])
    app.probe_enabled.set(False)
    app._on_probe_click(event())
    assert app.probed_element is None
    app.probe_enabled.set(True)
    app._on_probe_click(event(app.figure.axes[1]))
    assert app.probed_element is None
    app.toolbar.pan()
    app._on_probe_click(event())
    assert app.probed_element is None
    app.toolbar.pan()
    app.busy = True
    app._on_probe_click(event())
    assert app.probed_element is None
    app.busy = False
    app._on_probe_click(event())
    assert app.probed_element == 0
    app._on_probe_click(SimpleNamespace(inaxes=app.result_axes, button=1, xdata=-.01, ydata=.05))
    assert app.probed_element is None and 'No displayed element' in app.probe_text.get('1.0', 'end')
    assert errors == []


def test_geometry_dialog_loads_async_and_retains_recipe_setup(workbench, monkeypatch, tmp_path):
    from pathlib import Path
    from types import SimpleNamespace
    from anvil import geometry_ui
    from anvil.geometry import GeometryRequest
    from anvil.regions import read_mesh_project
    root, app, errors = workbench
    project = read_mesh_project(Path(__file__).resolve().parents[1]/'examples'/'tension-mesh-project.json')
    calls = []
    def mesher(request, output):
        calls.append(request)
        return SimpleNamespace(project=project, directory=tmp_path)
    monkeypatch.setattr(geometry_ui, 'generate_geometry_mesh', mesher)
    monkeypatch.setattr(geometry_ui.messagebox, 'showinfo', lambda *a, **k: None)
    dialog = geometry_ui.GeometryDialog(app.mesh_panel, on_generated=app.mesh_panel.load_project)
    dialog.recipe = GeometryRequest(setup=project.setup)
    dialog.vars['preset'].set('recipe setup')
    assert dialog.request().setup == project.setup
    dialog.generate()
    assert dialog.busy
    assert str(dialog.generate_button['state']) == 'disabled'
    wait_for_job(root, dialog)
    assert len(calls) == 1
    assert app.mesh_panel.project() == project
    assert app.case is None
    app.mesh_panel.build()
    assert app.mesh_project == project
    assert errors == []


def test_geometry_dialog_failure_retains_previous_project(workbench, monkeypatch):
    from pathlib import Path
    from anvil import geometry_ui
    from anvil.regions import read_mesh_project
    root, app, errors = workbench
    project = read_mesh_project(Path(__file__).resolve().parents[1]/'examples'/'tension-mesh-project.json')
    app.mesh_panel.load_project(project)
    def broken(*args, **kwargs):
        raise RuntimeError('meshing diagnostics retained')
    monkeypatch.setattr(geometry_ui, 'generate_geometry_mesh', broken)
    dialog = geometry_ui.GeometryDialog(app.mesh_panel, on_generated=app.mesh_panel.load_project)
    dialog.vars['shape'].set('filleted_l_bracket')
    dialog.refresh()
    assert str(dialog.widgets['hole_radius_m']['state']) == 'disabled'
    assert str(dialog.widgets['fillet_radius_m']['state']) == 'normal'
    dialog.generate()
    dialog.close()
    assert dialog.winfo_exists()
    wait_for_job(root, dialog)
    assert app.mesh_panel.project() == project
    assert 'diagnostics retained' in errors[0][1]
    assert str(dialog.generate_button['state']) == 'normal'
    dialog.destroy()


def test_beam_dialog_reference_and_export_retain_workbench(workbench, monkeypatch, tmp_path):
    from anvil.beam_ui import BeamDialog
    root, app, errors = workbench
    original = app.case
    monkeypatch.chdir(tmp_path)
    dialog = BeamDialog(app)
    dialog.reference()
    assert 'CLOSED-FORM REFERENCE ONLY' in dialog.output.get('1.0', 'end')
    dialog.export()
    assert 'native solver not run' in dialog.output.get('1.0', 'end')
    dialog.vars['length_m'].set('1.2')
    assert 'Inputs changed' in dialog.output.get('1.0', 'end')
    assert len(list(tmp_path.glob('runs/beam-export-*/model.bdf'))) == 1
    assert app.case == original and app.result is None
    assert errors == []
    dialog.destroy()


def test_beam_dialog_async_check_and_failure(workbench, monkeypatch, tmp_path):
    from types import SimpleNamespace
    from anvil import beam_ui
    root, app, errors = workbench
    original = app.case
    def check(*args, **kwargs):
        return SimpleNamespace(directory=tmp_path, report={'native_version': '19.0.0', 'status': 'beam_check_passed', 'checks': {'rotation_relative': 1e-7}})
    monkeypatch.setattr(beam_ui, 'check_mystran_beam', check)
    dialog = beam_ui.BeamDialog(app)
    dialog.run()
    assert dialog.busy
    wait_for_job(root, dialog)
    assert 'beam_check_passed' in dialog.output.get('1.0', 'end')
    def broken(*args, **kwargs):
        raise RuntimeError('Beam diagnostics retained')
    monkeypatch.setattr(beam_ui, 'check_mystran_beam', broken)
    dialog.run()
    wait_for_job(root, dialog)
    assert 'diagnostics retained' in errors[-1][1]
    assert app.case == original
    dialog.destroy()


def test_background_job_collects_unreachable_tk_variables_on_ui_thread(workbench):
    import gc
    import threading
    import tkinter as tk
    import weakref
    from anvil.service import solve_case
    root, app, errors = workbench
    owner = threading.get_ident()
    finalized = []
    case = app.case
    enabled = gc.isenabled()
    gc.disable()  # Make the worker's explicit collection a deterministic regression.
    try:
        variable = tk.StringVar(master=root, value='unreachable cycle')
        variable.self_cycle = variable
        weakref.finalize(variable, lambda: finalized.append(threading.get_ident()))
        del variable
        def operation(_progress):
            gc.collect()
            return solve_case(case)
        app._start_job('solve', operation)
        wait_for_job(root, app)
        assert finalized == [owner]
        assert app.result is not None and errors == []
    finally:
        if enabled:
            gc.enable()
        gc.collect()


def test_beam_saved_review_reopens_without_solver_and_exports(workbench, monkeypatch, tmp_path):
    import sys
    from anvil import beam_ui
    from anvil.beams import BeamCantilever
    from anvil.beam_archives import read_beam_run
    from anvil.mystran_beams import check_mystran_beam
    from test_mystran_beams import fake_beam_execution
    root, app, errors = workbench
    original = app.case
    beam = BeamCantilever(angle_deg=37, axial_force_n=700)
    fake_beam_execution(monkeypatch, beam)
    checked = check_mystran_beam(beam, tmp_path/'checks', executable=sys.executable)
    def forbidden(*a, **k):raise AssertionError('Opening a beam run must not execute a solver')
    monkeypatch.setattr('anvil.mystran_native._execute', forbidden)
    dialog = beam_ui.BeamDialog(app)
    dialog.load_run(checked.directory)
    root.update()
    assert dialog.loaded.beam == beam
    assert len(dialog.table.get_children()) == beam.elements+1
    assert 'VERIFIED SAVED BEAM RUN' in dialog.output.get('1.0', 'end')
    assert dialog.figure.axes[0].lines[2].get_label() == 'Native grid polyline'
    monkeypatch.setattr(beam_ui.filedialog, 'askdirectory', lambda **k: str(tmp_path/'portable'))
    monkeypatch.setattr(beam_ui.messagebox, 'showinfo', lambda *a, **k: None)
    dialog.save_run()
    portable = next((tmp_path/'portable').glob('beam-run-*'))
    assert read_beam_run(portable).nodal == dialog.loaded.nodal
    monkeypatch.setattr(beam_ui.filedialog, 'asksaveasfilename', lambda **k: str(tmp_path/'nodes.csv'))
    dialog.export_csv()
    assert (tmp_path/'nodes.csv').is_file()
    previous = dialog.loaded
    with pytest.raises(Exception):dialog.load_run(tmp_path/'missing')
    assert dialog.loaded is previous
    dialog.vars['end_moment_nm'].set('10')
    assert dialog.loaded is None and not dialog.table.get_children()
    assert all(str(button['state']) == 'disabled' for button in dialog.review_buttons)
    assert app.case == original and errors == []
    dialog.destroy()


def test_engineering_workspace_build_presets_and_retain_main_case(workbench,monkeypatch,tmp_path):
    from anvil import engineering_ui
    from anvil.thermal import ThermalCase
    root,app,errors=workbench;original=app.case;dialog=engineering_ui.EngineeringDialog(app)
    for preset in ['Portal frame','Flat shell','Conduction','Thermal expansion']:
        dialog.preset.set(preset);dialog.build();root.update()
        assert dialog.request.name and dialog.loaded is None
        if preset=='Thermal expansion':assert isinstance(dialog.request,ThermalCase) and dialog.request.mechanical
    monkeypatch.setattr(engineering_ui.filedialog,'asksaveasfilename',lambda **kw:str(tmp_path/'thermal.json'));dialog.save_model()
    monkeypatch.setattr(engineering_ui.filedialog,'askopenfilename',lambda **kw:str(tmp_path/'thermal.json'));dialog.open_model()
    assert dialog.request.mechanical and app.case==original
    assert [app.input_tabs.tab(i,'text') for i in app.input_tabs.tabs()]==['Plate builder','Mesh project','Mesh study']
    assert errors==[];dialog.destroy()


def test_engineering_workspace_native_worker_reopens_and_recovers_failure(workbench,monkeypatch,tmp_path):
    import sys
    from anvil import engineering_ui,mystran_native as native
    from anvil.engineering_examples import portal_frame
    from test_engineering import frame_reference,bar_text
    from test_mystran_native import f06_text
    root,app,errors=workbench;original=app.case;c=portal_frame();u,r,f=frame_reference(c);monkeypatch.chdir(tmp_path)
    def execute(argv,cwd,timeout_s,label,*,on_start=None,**kw):
        (cwd/f'{label}.stdout.log').write_text('MYSTRAN Version 19.0.0',encoding='ascii');(cwd/f'{label}.stderr.log').write_text('',encoding='ascii')
        if label=='solve':on_start();(cwd/'model.F06').write_text(f06_text(u,r).replace('* * * END OF JOB * * *','')+bar_text(c,f),encoding='ascii')
    monkeypatch.setattr(native,'_execute',execute);dialog=engineering_ui.EngineeringDialog(app);dialog.executable.set(sys.executable);dialog.run();wait_for_job(root,dialog)
    assert dialog.loaded and 'VERIFIED SAVED RUN' in dialog.output.get('1.0','end')
    assert len(dialog.figure.axes[0].lines)==6 and app.case==original
    def forbidden(*a,**k):raise AssertionError('Saved review must not locate or run a native solver')
    monkeypatch.setattr(native,'_execute',forbidden);dialog.load_run(dialog.loaded['directory'])
    monkeypatch.setattr(engineering_ui.filedialog,'askdirectory',lambda **k:str(tmp_path/'csv'));monkeypatch.setattr(engineering_ui.messagebox,'showinfo',lambda *a,**k:None);dialog.export_csv()
    assert len(list((tmp_path/'csv').glob('*/nodes.csv')))==1
    monkeypatch.setattr(engineering_ui.messagebox,'showerror',lambda *a,**k:None);dialog.run();wait_for_job(root,dialog)
    assert not dialog.busy and 'Saved review' in dialog.output.get('1.0','end');dialog.destroy()


def test_native_solver_picker_keeps_independent_paths(workbench, monkeypatch):
    from anvil.gui import filedialog
    from anvil.backends.kratos import KratosBackend
    from anvil.backends.mystran import MystranBackend
    root, app, errors = workbench
    assert tuple(app.backend_combo["values"]) == ("solidspy", "mystran", "kratos")
    for backend, path in [("mystran", "mystran.exe"), ("kratos", "kratos/python.exe")]:
        app.backend.set(backend)
        app._sync_buttons()
        monkeypatch.setattr(filedialog, "askopenfilename", lambda **_: path)
        app.select_native_executable()
    assert isinstance(app._configured_backend(), KratosBackend)
    assert app._configured_backend().python == "kratos/python.exe"
    assert "Kratos" in app.native_button["text"]
    assert "Kratos" in app.study_button["text"]
    monkeypatch.setattr(filedialog, "askopenfilename", lambda **_: "")
    app.select_native_executable()
    assert app.kratos_python.get() == "kratos/python.exe"
    app.backend.set("mystran")
    assert isinstance(app._configured_backend(), MystranBackend)
    assert app._configured_backend().executable == "mystran.exe"
    app.backend.set("solidspy")
    app._sync_buttons()
    assert app._configured_backend() == "solidspy"
    assert str(app.native_button["state"]) == "disabled"
    assert errors == []


def test_kratos_missing_interpreter_failure_and_recovery(workbench, tmp_path):
    from anvil.cases import PlateDefinition
    root, app, errors = workbench
    plate = PlateDefinition(nx=2, ny=1, mode="tension")
    app.set_case(plate.to_case(), plate=plate)
    app.backend.set("kratos")
    app.kratos_python.set(str(tmp_path / "missing-python.exe"))
    app.solve()
    assert str(app.native_button["state"]) == "disabled"
    app.solve()
    wait_for_job(root, app)
    assert app.result is None
    assert "Kratos native solve failed" in errors[-1][1]
    assert "No fallback solver" in errors[-1][1]
    assert str(app.export_button["state"]) == "disabled"
    app.start_study()
    wait_for_job(root, app)
    assert app.study.report.stop_reason == "solver_failed"
    assert not app.study.results
    app.backend.set("solidspy")
    app.solve()
    wait_for_job(root, app)
    assert app.result.backend == "solidspy"


@pytest.mark.skipif(__import__("os").environ.get("ANVIL_KRATOS_TEST") != "1",
                    reason="Opt-in genuine Kratos desktop lifecycle")
@pytest.mark.parametrize("project", [False, True])
def test_real_kratos_desktop_solve_study_export_reopen(workbench, monkeypatch, tmp_path, project):
    import os
    from pathlib import Path
    from anvil.cases import PlateDefinition
    from anvil.gui import filedialog
    from anvil.regions import read_mesh_project
    from anvil.archives import read_run
    root, app, errors = workbench
    monkeypatch.chdir(tmp_path)
    app.backend.set("kratos")
    app.kratos_python.set(os.environ["ANVIL_KRATOS_PYTHON"])
    if project:
        mesh_project = read_mesh_project(Path(__file__).resolve().parents[1] / "examples" / "tension-mesh-project.json")
        app.mesh_panel.load_project(mesh_project)
        app.mesh_panel.build()
    else:
        plate = PlateDefinition(nx=2, ny=1, mode="tension", force_n=100)
        app.set_case(plate.to_case(), plate=plate)
    app.solve()
    wait_for_job(root, app)
    assert app.result.backend == "kratos"
    assert app.result.backend_version == "10.4.4"
    app.study_levels.set("3")
    app.start_study()
    wait_for_job(root, app)
    assert len(app.study.results) == 3
    assert all(result.backend == "kratos" for result in app.study.results)
    app.use_finest()
    assert app.result.backend == "kratos"
    monkeypatch.setattr(filedialog, "askdirectory", lambda **_: str(tmp_path / "exports"))
    app.export()
    app.export_mesh_study()
    runs = list((tmp_path / "exports").glob("*/result.json"))
    assert len(runs) == 1
    assert read_run(runs[0].parent).result.backend == "kratos"
    assert errors == []
