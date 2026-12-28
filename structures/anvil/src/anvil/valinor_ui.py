"""Desktop exchange for closed VALINOR projects. All transfers produce new files."""

from concurrent.futures import Future
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Thread

from PySide6 import QtCore as C, QtWidgets as Q

from .branding import QT_STYLESHEET
from .io import write_json_record
from .valinor import transfer
from .valinor_launch import PLANAR, SOLIDS, launch_copy


def _label(text):
    label = Q.QLabel()
    label.setTextFormat(C.Qt.PlainText)
    label.setText(text)
    label.setWordWrap(True)
    label.setTextInteractionFlags(C.Qt.TextSelectableByMouse)
    return label


def _write(action, source, options):
    if isinstance(source, Path):
        return transfer(action, model=source, **options)
    with TemporaryDirectory(prefix="anvil-editor-") as folder:
        path = Path(folder) / "editor-model.json"
        write_json_record(source, path)
        return transfer(action, model=path, **options)


class ProjectDialog(Q.QDialog):
    def __init__(self, parent=None, *, current=None):
        super().__init__(parent)
        self.current, self.model = current, None
        self.path = self.state = self.task = None
        self.setWindowTitle("ANVIL  /  VALINOR project copies")
        self.resize(900, 560)
        self.setMinimumSize(760, 490)
        self.setStyleSheet(QT_STYLESHEET)
        layout = Q.QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 16)
        layout.setSpacing(10)
        heading = _label("VALINOR   /   Project copies")
        heading.setObjectName("workflowHeading")
        layout.addWidget(heading)
        layout.addWidget(_label("Close the source in VALINOR first. ANVIL writes each change to a new file."))
        self.panel = Q.QWidget()
        layout.addWidget(self.panel, 1)
        panel = Q.QVBoxLayout(self.panel)
        panel.setContentsMargins(0, 0, 0, 0)
        panel.setSpacing(10)

        def row():
            line = Q.QHBoxLayout()
            panel.addLayout(line)
            return line

        def button(line, text, slot):
            widget = Q.QPushButton(text)
            widget.setAutoDefault(False)
            widget.clicked.connect(slot)
            line.addWidget(widget)
            return widget

        project = row()
        button(project, "Browse project…", self.choose_project)
        self.project_name = _label("No project selected")
        project.addWidget(self.project_name, 1)
        self.history = Q.QComboBox()
        self.history.setAccessibleName("Project revision")
        self.history.setFixedWidth(265)
        self.history.activated.connect(self.change_revision)
        project.addWidget(self.history)

        self.documents = Q.QTreeWidget()
        self.documents.setObjectName("workflowList")
        self.documents.setAccessibleName("Project documents")
        self.documents.setHeaderLabels(["Document", "Owner", "Format", "Edit", "Bytes", "ID"])
        self.documents.setRootIsDecorated(False)
        self.documents.setAlternatingRowColors(True)
        for i, width in enumerate((218, 115, 130, 55, 90)):
            self.documents.setColumnWidth(i, width)
        self.documents.currentItemChanged.connect(self._selection)
        panel.addWidget(self.documents, 1)

        read = row()
        self.review = button(read, "Review model", lambda: self.read("review"))
        self.extract = button(read, "Extract JSON…", lambda: self.read("extract"))
        self.open_copy = button(read, "Open a copy…", lambda: self.read("open"))
        read.addStretch()
        read.addWidget(_label("Historical revisions are read-only."))
        group = Q.QGroupBox("Model to save")
        panel.addWidget(group)
        editor = Q.QHBoxLayout(group)
        self.use_current = Q.QCheckBox("Current editor")
        self.use_current.setVisible(current is not None)
        self.use_current.setChecked(current is not None)
        self.use_current.toggled.connect(self.refresh)
        editor.addWidget(self.use_current)
        button(editor, "Choose JSON…", self.choose_model)
        self.source = _label("")
        editor.addWidget(self.source, 1)
        self.create = button(editor, "New project…", lambda: self.write("create"))
        self.add = button(editor, "Add to copy…", lambda: self.write("add"))
        self.revise = button(editor, "Revise in copy…", lambda: self.write("revise"))

        footer = Q.QHBoxLayout()
        layout.addLayout(footer)
        self.status = _label("Browse a project or choose a model for a new project.")
        self.status.setMinimumHeight(52)
        footer.addWidget(self.status, 1)
        self.done_button = button(footer, "Close", self.reject)
        self.poll = C.QTimer(self)
        self.poll.timeout.connect(self._finish)
        self.refresh()

    def _start(self, operation, callback):
        if self.task:
            raise RuntimeError("Wait for the active transfer to finish.")
        future = Future()
        self.task = (future, callback)
        self.panel.setEnabled(False)
        self.done_button.setEnabled(False)
        self.status.setText("Verifying project data…")

        def work():
            try:
                future.set_result(operation())
            except Exception as exc:
                future.set_exception(exc)

        Thread(target=work, name="ANVIL transfer", daemon=True).start()
        self.poll.start(40)

    def _finish(self):
        future, callback = self.task
        if not future.done():
            return
        self.poll.stop()
        self.task = None
        self.panel.setEnabled(True)
        self.done_button.setEnabled(True)
        try:
            callback(future.result())
        except Exception as exc:
            self.status.setText(str(exc)[:400])
        self.refresh()

    def reject(self):
        if not self.task:
            super().reject()

    def closeEvent(self, event):
        if self.task:
            event.ignore()
        else:
            super().closeEvent(event)

    def selected(self):
        item = self.documents.currentItem()
        return item.data(0, C.Qt.UserRole) if item else None

    def _selection(self):
        self.refresh()
        doc = self.selected()
        if doc:
            role = "ANVIL model" if doc["supported"] else "Preserved • unavailable for editing here"
            self.status.setText(f"{role}  /  {doc['id']}\nSHA-256  {doc['sha256']}")

    def refresh(self):
        doc = self.selected()
        active = bool(doc and doc["supported"])
        writable = bool(self.state and not self.state["revision"])
        editor = self.use_current.isChecked()
        ready = editor or self.model is not None
        self.source.setText("Editor snapshot" if editor else self.model.name if self.model else "No model")
        self.history.setEnabled(bool(self.state))
        for button in (self.review, self.extract, self.open_copy):
            button.setEnabled(active)
        self.create.setEnabled(ready)
        self.add.setEnabled(ready and writable)
        self.revise.setEnabled(ready and writable and active)

    def choose_model(self):
        name, _ = Q.QFileDialog.getOpenFileName(self, "Open input model", "", "ANVIL (*.json)")
        if name:
            self.model = Path(name)
            self.use_current.setChecked(False)
            self.source.setToolTip(name)
            self.refresh()

    def choose_project(self):
        name, _ = Q.QFileDialog.getOpenFileName(self, "Inspect project", "", "VALINOR (*.valinor)")
        if name:
            self.inspect(name)

    def change_revision(self, index):
        revision = self.history.itemData(index)
        if self.state and revision != self.state["revision"]:
            self.inspect(self.path, revision, self.state["snapshot"])

    def inspect(self, path, revision=None, expected=None, focus=None):
        path = Path(path)
        self.path = self.state = None
        self.documents.clear()
        self.history.clear()
        self.project_name.setText("No project selected")
        self.project_name.setToolTip("")
        self.refresh()

        def loaded(state):
            self.path, self.state = path, state
            self.project_name.setText(path.name)
            self.project_name.setToolTip(str(path))
            self.history.addItem(f"Current • generation {state['generation']}", None)
            for rev in reversed(state["history"]):
                self.history.addItem(f"{rev['name']} • {rev['created'][:19]}", rev["id"])
                if revision == rev["id"]:
                    self.history.setCurrentIndex(self.history.count() - 1)
            active = None
            for doc in state["documents"]:
                item = Q.QTreeWidgetItem([str(doc[k]) for k in
                                          ("name", "owner", "format", "sequence", "bytes", "id")])
                item.setData(0, C.Qt.UserRole, doc)
                self.documents.addTopLevelItem(item)
                if doc["id"] == focus or (active is None and doc["supported"]):
                    active = item
            self.status.setText("No supported ANVIL models in this revision.")
            if active:
                self.documents.setCurrentItem(active)
            if focus:
                self.status.setText(f"Saved and verified {path.name}. The new project is selected.")

        self._start(lambda: transfer("list", project=path, revision=revision, expected=expected), loaded)

    def write(self, action):
        options = {}
        if action != "create":
            if not self.state or self.state["revision"]:
                return
            options.update(project=self.path, expected=self.state["snapshot"])
        if action == "revise":
            doc = self.selected()
            question = Q.QMessageBox(self)
            question.setWindowTitle("Revise model")
            question.setTextFormat(C.Qt.PlainText)
            question.setText(f"Replace {doc['name']} ({doc['id']}) in a new project copy?\n"
                             "The previous model will remain available in history.")
            question.setStandardButtons(Q.QMessageBox.Yes | Q.QMessageBox.Cancel)
            question.setDefaultButton(Q.QMessageBox.Cancel)
            if question.exec() != Q.QMessageBox.Yes:
                return
            options["document"] = doc["id"]
        name, _ = Q.QFileDialog.getSaveFileName(self, "New project file", "Project.valinor",
                                                  "VALINOR (*.valinor)")
        if not name:
            return
        options["output"] = name
        try:
            source = self.current().model_copy(deep=True) if self.use_current.isChecked() else self.model
        except Exception as exc:
            self.status.setText(str(exc)[:400])
            return

        def saved(result):
            self.inspect(result["output"], expected=result["snapshot"], focus=result["document"])

        self._start(lambda: _write(action, source, options), saved)

    def read(self, action):
        doc = self.selected()
        options = dict(project=self.path, document=doc["id"], expected=self.state["snapshot"],
                       revision=self.state["revision"])
        if action != "review":
            name, _ = Q.QFileDialog.getSaveFileName(self, "New model file", "Edit.json", "ANVIL (*.json)")
            if not name:
                return
            options["output"] = name

        def done(result):
            if action == "review":
                self.status.setText("{kind}   /   {nodes:,} nodes   /   {elements:,} elements   /   "
                                    "{bodies:,} bodies\n{cases:,} cases   /   {supports:,} supports   /   "
                                    "{loads:,} loads   /   {bytes:,} bytes".format(**result))
                return
            model, path = result["model"], result["output"]
            info = f"Extracted {model['kind']} to {path}."
            if action == "open":
                if model["kind"] in PLANAR | SOLIDS:
                    launch_copy(path, model)
                else:
                    info += " Open this input in its ANVIL analysis tool."
            self.status.setText(info)

        verb = "review" if action == "review" else "extract"
        self._start(lambda: transfer(verb, **options), done)


def browse(path=None):
    app = Q.QApplication.instance() or Q.QApplication([sys.argv[0]])
    dialog = ProjectDialog()
    if path:
        dialog.inspect(path)
    dialog.exec()
    return 0
