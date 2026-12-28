"""Qt side of a live VALINOR model. Every method runs on the GUI thread."""

from PySide6 import QtCore as C, QtGui as G, QtWidgets as Q

from .solid_qt_ui import SolidWorkbench
from .structural_project_ui import StructuralProjectEditor
from .valinor_launch import show_solid


class ProjectWindow(StructuralProjectEditor):
    """Keep the load-case editor available while the existing workbench solves."""

    def __init__(self, project, owner):
        super().__init__(project)
        self.owner = owner
        self.solver = None

    def accept(self):
        if self.result_project is None:
            return
        if self.solver is not None and self.solver.isVisible():
            self.solver.raise_()
            self.message.setText("Close the previous solve window before starting a new analysis.")
            return
        self.solver = SolidWorkbench(startup_preset=False)
        self.solver.set_mesh(self.result_project.mesh)
        self.solver.setWindowTitle("ANVIL  /  Separate structural analysis")
        self.solver.show()
        self.solver.start_job("structural-project", self.result_project,
                              executable=self.solver.value("executable") or None)

    def reject(self):
        if self.owner.connected:
            self.owner.request_close()
        else:
            super().reject()


class Editor(C.QObject):
    def __init__(self):
        super().__init__()
        self.window = None
        self.connected = self.save = self.close = False
        self.edits = 0

    def eventFilter(self, watched, event):
        if self.connected and watched is self.window and event.type() == C.QEvent.Close:
            self.request_close()
            event.ignore()
            return True
        if (self.connected and event.type() in (C.QEvent.KeyPress, C.QEvent.MouseButtonRelease,
                                               C.QEvent.Wheel, C.QEvent.InputMethod)
                and isinstance(watched, Q.QWidget) and watched.window() is self.window):
            self.edits += 1
        return False

    def request_close(self):
        self.close = True
        self.label.setText("Waiting for VALINOR to save and close…")

    def request_save(self):
        self.save = True
        self.label.setText("Save requested in VALINOR…")

    def open(self, name, kind, model):
        if self.window is not None:
            raise ValueError("A workbench is already open.")
        if kind == "structural_project":
            window = ProjectWindow(model, self)
            layout = window.layout()
        else:
            window = SolidWorkbench(startup_preset=False)
            show_solid(window, kind, model)
            layout = window.workspace_layout
        self.window = window
        try:
            baseline = self.capture(False)
        except Exception:
            self.window = None
            window.deleteLater()
            raise
        self.connected = True
        window.setWindowTitle(f"ANVIL  /  {name}  /  VALINOR")
        bar = Q.QHBoxLayout()
        self.label = Q.QLabel("VALINOR  /  Editing a project working copy")
        self.label.setTextFormat(C.Qt.PlainText)
        bar.addWidget(self.label, 1)
        self.controls = []
        for text, slot in (("Save in VALINOR", self.request_save), ("Return to VALINOR", self.request_close)):
            button = Q.QPushButton(text)
            button.setAutoDefault(False)
            button.clicked.connect(slot)
            bar.addWidget(button)
            self.controls.append(button)
        layout.insertLayout(0, bar)
        self.shortcut = G.QShortcut(G.QKeySequence.StandardKey.Save, window)
        self.shortcut.activated.connect(self.request_save)
        Q.QApplication.instance().installEventFilter(self)
        window.show()
        return baseline

    def observe(self):
        w = self.window
        if isinstance(w, ProjectWindow):
            marker = w._editor_state()
        else:
            marker = (id(w.case), id(w.mesh), w.geometry_dirty,
                      tuple((key, w.value(key)) for key, widget in w.inputs.items()
                            if isinstance(widget, (Q.QLineEdit, Q.QComboBox))))
        return (self.edits, marker), {"save": self.save, "close": self.close}

    def capture(self, freeze):
        w = self.window
        if Q.QApplication.activeModalWidget() is not None:
            raise ValueError("Finish the open ANVIL dialog first.")
        if isinstance(w, ProjectWindow):
            if w.solver is not None and w.solver.isVisible() and freeze:
                raise ValueError("Finish the separate analysis and close its window first.")
            focus = w.focusWidget()
            if focus is not None and any(t.isAncestorOf(focus) for t in w.findChildren(Q.QTableWidget)):
                if not freeze:
                    raise ValueError("Finish the active table edit first.")
                w._close_button.setFocus()
            model = w.project()
        else:
            if w.busy or w.geometry_dirty or w.surface_preview is not None:
                raise ValueError("Finish the active job and apply a current volume mesh first.")
            model = w.solid_document()
        raw = (model.model_dump_json(indent=2) + "\n").encode("utf-8")
        if freeze:
            w.hide()
        return raw

    def focus(self):
        if self.window.isMinimized():
            self.window.showNormal()
        else:
            self.window.show()
        self.window.raise_()
        self.window.activateWindow()

    def polled(self):
        self.save = False

    def resume(self):
        self.close = False
        self.label.setText("VALINOR  /  Editing resumed")
        self.focus()

    def ack(self):
        self.label.setText("VALINOR  /  Working copy synchronized")

    def disconnect(self):
        if self.window is None:
            Q.QApplication.quit()
            return
        self.connected = False
        Q.QApplication.instance().removeEventFilter(self)
        self.shortcut.setEnabled(False)
        for button in self.controls:
            button.hide()
        self.label.setText("VALINOR disconnected. Save a standalone model before closing.")
        self.window.setWindowTitle("ANVIL  /  Offline copy")
        self.focus()
        Q.QApplication.instance().setQuitOnLastWindowClosed(True)

    def quit(self):
        self.connected = False
        Q.QApplication.instance().removeEventFilter(self)
        if isinstance(self.window, ProjectWindow):
            self.window.hide()
        else:
            self.window.close()
        Q.QApplication.quit()
