"""Real Qt/SKYFALL authoring acceptance. This check never starts a solver.

Run with ANVIL's desktop runtime and the suite source directories on PYTHONPATH.
The output directory is newly created and contains a portable .skyfall package.
"""
import argparse
import copy
import hashlib
import importlib
import json
from pathlib import Path
import subprocess
import sys

import gmsh  # Preload native DLL search directories before Qt/VTK on Windows.
import numpy as np
from PySide6 import QtCore, QtWidgets as Q

from anvil.analysis_tool_dialogs import TOOLS, open_tool
from anvil.solid_qt_ui import SolidWorkbench
from anvil.solids import EDGES, SolidCase, SolidMesh, SolidSupport
from skyfall.project_package import read_project_package, save_project_package
from skyfall.suite_native import capture, encode, restore


KEYS = ('airframe_shell', 'layered_composite', 'strength', 'general_fsi')


def fixture():
    corners = np.array([[0., 0, 0], [1., 0, 0], [0., 1, 0], [0., 0, 1]])
    nodes = np.vstack((corners, [(corners[a]+corners[b])/2 for a, b in EDGES]))
    mesh = SolidMesh(nodes=nodes.tolist(), tetrahedra=[tuple(range(10))])
    return SolidCase(mesh=mesh, supports=[SolidSupport(node=i) for i in (3, 7, 8, 9)])


def visit(parent, key, edit, output, active, qt):
    group, label, module_name, class_name = TOOLS[key]
    assert any(g == group and action.text() == label for g, action in parent.workflow_actions)
    cls = getattr(importlib.import_module(module_name), class_name)
    original_exec = cls.exec
    errors = []

    def execute(dialog):
        dialog.setAttribute(QtCore.Qt.WA_DontShowOnScreen)

        def inspect():
            try:
                assert Q.QApplication.activeModalWidget() is dialog
                assert parent._skyfall_pressure_dialog is dialog
                if key == 'airframe_shell':
                    if edit:
                        dialog.fields['skin_thickness'].setText('1e-')
                    assert dialog.fields['skin_thickness'].text() == '1e-'
                    assert dialog.loaded is None and dialog.case is None
                elif key == 'layered_composite':
                    if edit:
                        dialog.editor.setPlainText('{"plies": [')
                    assert dialog.editor.toPlainText() == '{"plies": ['
                    assert dialog.loaded is None
                elif key == 'strength':
                    if edit:
                        dialog.source_directory.setText(str(output/'missing-source'))
                        dialog.editor.setPlainText('{"allowables": [')
                    assert dialog.editor.toPlainText() == '{"allowables": ['
                    assert dialog.source_directory.text() == str(output/'missing-source')
                    assert dialog.archive is None and dialog.result is None
                    assert not dialog.export_button.isEnabled()
                elif key == 'general_fsi':
                    if edit:
                        dialog.fields['relaxation'].setText('1e-')
                        dialog.fields['pressure_bundle'].setText(str(output/'missing-pressure'))
                    assert dialog.fields['relaxation'].text() == '1e-'
                    assert dialog.fields['pressure_bundle'].text() == str(output/'missing-pressure')
                    assert dialog.prepared is None and not dialog.run_button.isEnabled()
                else:
                    raise AssertionError('Missing explicit acceptance for '+key)
                try:
                    capture(parent, 'ANVIL', output)
                except ValueError as exc:
                    assert 'dialog' in str(exc)
                else:
                    raise AssertionError('Active modal editor did not block capture')
            except BaseException as exc:
                errors.append(exc)
            finally:
                dialog.close()

        QtCore.QTimer.singleShot(0, inspect)
        return original_exec(dialog)

    cls.exec = execute
    try:
        open_tool(parent, key)
    finally:
        cls.exec = original_exec
    qt.processEvents()
    if errors:
        raise errors[0]
    assert parent.active_case().model_dump(mode='json') == active
    assert parent.loaded is None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    qt = Q.QApplication.instance() or Q.QApplication([])
    qt.setQuitOnLastWindowClosed(False)
    source = SolidWorkbench(hosted=True)
    source.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
    case = fixture()
    source.set_mesh(case.mesh)
    source.case = case
    source.inputs['step'].setText('')  # This fixture has no associated CAD file.
    active = source.active_case().model_dump(mode='json')
    source._skyfall_linked_mesh = linked = source.mesh
    target = None
    checks = []
    try:
        for key in KEYS:
            visit(source, key, True, output, active, qt)
            checks.append('edit:'+key)
        assert source._skyfall_linked_mesh is linked
        drafts = copy.deepcopy(source._anvil_tool_documents)
        records = capture(source, 'ANVIL', output)
        state = json.loads(records['native'])
        assert state['version'] == 2 and state['tool_documents'] == drafts
        packet = output/'advanced-analysis.skyfall'
        save_project_package(packet, records, replace_existing=False)
        saved = read_project_package(packet)
        assert saved == records
        source._anvil_tool_documents['strength']['request_text'] = 'after capture'
        assert json.loads(saved['native'])['tool_documents'] == drafts
        checks.append('package-isolation')

        target = SolidWorkbench(hosted=True)
        target.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
        restore(target, 'ANVIL', output, saved, native=True)
        assert target._anvil_tool_documents == drafts and target.loaded is None
        for key in KEYS:
            visit(target, key, False, output, active, qt)
            checks.append('restore:'+key)
        assert json.loads(capture(target, 'ANVIL', output)['native']) == state
        checks.append('exact-recapture')

        before = copy.deepcopy(target._anvil_tool_documents)
        input_before = target.value('E')
        broken = copy.deepcopy(state)
        broken['inputs']['E'] = '123'
        broken['tool_documents']['arbitrary.module'] = {}
        try:
            restore(target, 'ANVIL', output, dict(saved, native=encode(broken)), native=True)
        except ValueError as exc:
            assert 'tool document' in str(exc)
        else:
            raise AssertionError('Unknown tool document was accepted')
        assert target._anvil_tool_documents == before and target.value('E') == input_before
        assert target.active_case().model_dump(mode='json') == active
        checks.append('invalid-before-mutation')

        old = copy.deepcopy(state)
        old.pop('tool_documents')
        old['version'] = 1
        restore(target, 'ANVIL', output, dict(saved, native=encode(old)), native=True)
        assert target._anvil_tool_documents == {}
        assert target.active_case().model_dump(mode='json') == active
        checks.append('legacy-clears-foreign-drafts')
        repo = Path(__file__).resolve().parents[3]
        head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=repo, text=True).strip()
        source_files = {}
        for module in list(sys.modules.values()):
            filename = getattr(module, '__file__', None)
            if not filename:
                continue
            path = Path(filename).resolve()
            if path.suffix == '.py' and path.is_relative_to(repo) and path.is_file():
                source_files[path.relative_to(repo).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
        dirty = bool(subprocess.check_output(['git', 'status', '--porcelain'], cwd=repo, text=True).strip())
        report = dict(passed=True, head=head, source_dirty=dirty, source_files=source_files,
                      tools=list(KEYS), checks=checks, packet=str(packet),
                      scope='Real Qt registry, incomplete drafts, verified SKYFALL package and restore. No solver executed.')
        (output/'report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
        print(json.dumps(report, indent=2))
    finally:
        source.close()
        if target is not None:
            target.close()
        qt.processEvents()


if __name__ == '__main__':
    main()
