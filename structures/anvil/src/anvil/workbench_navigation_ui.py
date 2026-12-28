"""Discoverable navigation over the existing ANVIL analysis services."""
from PySide6 import QtCore, QtGui, QtWidgets as Q
from .workbench_navigation import WorkflowStep, next_step
from .solid_workspace_ui import refresh_panels


class WorkspacePanels(Q.QStackedWidget):
    """The current page is shared by the stage bar, search and guided actions."""
    def addItem(self, widget, title):
        widget.setAccessibleName(title)
        return self.addWidget(widget)

    def itemText(self, index):
        return self.widget(index).accessibleName()


STAGES = (
    ("Geometry", "Geometry"),
    ("Mesh", "Volume mesh"),
    ("Setup", "Material, supports and loads"),
    ("Solve", "Analysis and mode shapes"),
    ("Results", "5  Results"),
)


class WorkflowBrowser(Q.QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("ANVIL workflows")
        self.resize(760, 560)
        layout = Q.QVBoxLayout(self)
        heading = Q.QLabel("Choose your next task")
        heading.setObjectName("workflowHeading")
        layout.addWidget(heading)
        self.search = Q.QLineEdit()
        self.search.setPlaceholderText("Search workflows — thermal, modal, contact, WHISPER…")
        self.search.setAccessibleName("Search workflows")
        self.search.setClearButtonEnabled(True)
        layout.addWidget(self.search)
        self.list = Q.QTreeWidget()
        self.list.setObjectName("workflowList")
        self.list.setHeaderLabels(["Workflow", "Workspace"])
        self.list.setRootIsDecorated(False)
        self.list.setAlternatingRowColors(True)
        for group, action in parent.workflow_actions:
            item = Q.QTreeWidgetItem(self.list, [action.text(), group])
            item.setData(0, QtCore.Qt.UserRole, action)
        self.list.header().setSectionResizeMode(0, Q.QHeaderView.Stretch)
        self.list.header().setSectionResizeMode(1, Q.QHeaderView.ResizeToContents)
        layout.addWidget(self.list, 1)
        self.empty = Q.QLabel("No matching workflows. Try a broader search.")
        self.empty.hide()
        layout.addWidget(self.empty)
        self.open_button = Q.QPushButton("Open workflow")
        self.open_button.setDefault(True)
        layout.addWidget(self.open_button)
        self.search.textChanged.connect(self.filter)
        self.open_button.clicked.connect(self.activate)
        self.list.itemDoubleClicked.connect(self.activate)
        self.list.currentItemChanged.connect(self.update_open_button)
        for _, action in parent.workflow_actions:
            action.changed.connect(self.refresh_actions)
        self.filter("")
        self.search.setAccessibleDescription("Use Up and Down to choose a matching workflow.")
        self.search.installEventFilter(self)
        self.search.setFocus()

    def eventFilter(self, watched, event):
        if (watched is self.search and event.type() == QtCore.QEvent.Type.KeyPress
                and event.modifiers() == QtCore.Qt.KeyboardModifier.NoModifier):
            key = event.key()
            if key in (QtCore.Qt.Key.Key_Up, QtCore.Qt.Key.Key_Down):
                self.move_search_selection(1 if key == QtCore.Qt.Key.Key_Down else -1)
                return True
        return super().eventFilter(watched, event)

    def move_search_selection(self, direction):
        count = self.list.topLevelItemCount()
        start = self.list.indexOfTopLevelItem(self.list.currentItem())
        if start == -1 and direction < 0:
            start = count
        stop = count if direction > 0 else -1
        for index in range(start + direction, stop, direction):
            item = self.list.topLevelItem(index)
            if not item.isHidden() and not item.isDisabled():
                self.list.setCurrentItem(item)
                self.list.scrollToItem(item)
                break

    def filter(self, query):
        words = query.casefold().split()
        first = None
        current = self.list.currentItem()
        for index in range(self.list.topLevelItemCount()):
            item = self.list.topLevelItem(index)
            action = item.data(0, QtCore.Qt.UserRole)
            item.setText(0, action.text())
            item.setDisabled(not action.isEnabled())
            match = action.isVisible() and all(word in (item.text(0) + " " + item.text(1)).casefold() for word in words)
            item.setHidden(not match)
            if match and action.isEnabled() and first is None:
                first = item
        if current is None or current.isHidden() or current.isDisabled():
            current = first
        self.list.setCurrentItem(current)
        self.update_open_button()
        self.empty.setVisible(not any(not self.list.topLevelItem(i).isHidden()
                                     for i in range(self.list.topLevelItemCount())))

    def refresh_actions(self):
        self.filter(self.search.text())

    def update_open_button(self, *_):
        item = self.list.currentItem()
        self.open_button.setEnabled(item is not None and not item.isHidden()
                                    and not item.isDisabled() and not self.parent().busy)

    def activate(self, *_):
        item = self.list.currentItem()
        if item is None or item.isHidden() or self.parent().busy:
            return
        action = item.data(0, QtCore.Qt.UserRole)
        if action.isEnabled() and action.isVisible():
            self.accept()
            action.trigger()


class WorkbenchNavigationMixin:
    def build_navigation(self):
        toolbar = Q.QToolBar("Workspace", self)
        toolbar.setObjectName("stageBar")
        toolbar.setMovable(False)
        self.addToolBar(toolbar)
        self.stage_buttons = {}
        for number, (title, target) in enumerate(STAGES, 1):
            tab = Q.QToolButton()
            tab.setObjectName("stage")
            tab.setText(f"{number:02d}   {title}")
            tab.setAccessibleName(title)
            tab.setCheckable(True)
            tab.clicked.connect(lambda checked=False, page=target: self.show_setup_panel(page))
            toolbar.addWidget(tab)
            self.stage_buttons[title] = tab
            self.navigation_actions.append(tab)

        self.more_button = Q.QToolButton()
        self.more_button.setObjectName("more")
        self.more_button.setText("More")
        self.more_button.setPopupMode(Q.QToolButton.InstantPopup)
        self.more_button.setCheckable(True)
        more = Q.QMenu(self.more_button)
        for title in ("Loads and CFD", "Import and exchange", "nTop Automate export", "Nonlinear static settings", "Coupling foundation"):
            more.addAction(title, lambda checked=False, page=title: self.show_setup_panel(page))
        more.addSeparator()
        for group, action in self.workflow_actions:
            if group == "Exchange":
                more.addAction(action)
        more.addSeparator()
        more.addAction("Reset layout", self.reset_workspace_layout)
        self.more_button.setMenu(more)
        self.navigation_actions.append(self.more_button)
        toolbar.addWidget(self.more_button)
        space = Q.QWidget()
        space.setStyleSheet("background: transparent;")
        space.setSizePolicy(Q.QSizePolicy.Expanding, Q.QSizePolicy.Preferred)
        toolbar.addWidget(space)
        self.workflow_button = toolbar.addAction("Find tools  Ctrl+K", self.open_workflow_browser)
        self.workflow_button.setShortcut(QtGui.QKeySequence("Ctrl+K"))
        toolbar.addSeparator()
        for title, method, shortcut in [("Open", self.open_model, "Ctrl+O"),
                                        ("Save", self.save_model, "Ctrl+S")]:
            action = toolbar.addAction(title, lambda checked=False, callback=method: callback() if not self.busy else None)
            action.setToolTip(f"{title} model ({shortcut})")
            action.setShortcut(QtGui.QKeySequence(shortcut))
            self.navigation_actions.append(action)
        self.focus_action = toolbar.addAction("Focus  F11")
        self.focus_action.setCheckable(True)
        self.focus_action.setShortcut(QtGui.QKeySequence("F11"))
        self.focus_action.toggled.connect(lambda checked: self.model_panel.setVisible(not checked))
        self.navigation_actions.append(self.workflow_button)

        banner = Q.QFrame()
        banner.setObjectName("workflowBanner")
        banner.setMinimumHeight(36)
        row = Q.QHBoxLayout(banner)
        row.setContentsMargins(10, 4, 5, 4)
        row.setSpacing(14)
        self.workflow_title = Q.QLabel()
        self.workflow_title.setObjectName("workflowHeading")
        self.workflow_detail = Q.QLabel()
        self.workflow_detail.setObjectName("workflowDetail")
        self.workflow_detail.setWordWrap(True)
        row.addWidget(self.workflow_title)
        row.addWidget(self.workflow_detail, 1)
        self.next_button = Q.QPushButton()
        self.next_button.setObjectName("primary")
        self.next_button.clicked.connect(self.open_next_step)
        row.addWidget(self.next_button)
        self.workspace_layout.insertWidget(0, banner)
        self._workflow_state = None
        self.inspector.textChanged.connect(self.refresh_details)
        self.refresh_details()
        self.toolbox.currentChanged.connect(self.sync_stage)
        self.sync_stage()
        for key in ("loadtype", "shape", "analysis", "refine_region"):
            self.inputs[key].currentTextChanged.connect(self.refresh_workflow)
        self.focus_action.toggled.connect(self.refresh_workflow)
        self.timer.timeout.connect(self.refresh_workflow)
        self.refresh_workflow()

    def refresh_details(self):
        available = not self.inspector.document().isEmpty()
        self.details_toggle.setVisible(available)
        self.inspector.setVisible(available and self.details_toggle.isChecked())

    def reset_workspace_layout(self):
        self.focus_action.setChecked(False)
        self.tree_toggle.setChecked(False)
        self.details_toggle.setChecked(False)
        self.workspace_splitter.setSizes([390, max(300, self.workspace_splitter.width() - 390)])

    def sync_stage(self):
        page = self.toolbox.itemText(self.toolbox.currentIndex())
        for title, target in STAGES:
            self.stage_buttons[title].setChecked(target in page)
        if page != "Loads and CFD" and self.loads_ui.toggle.isChecked():
            self.loads_ui.toggle.setChecked(False)
        self.more_button.setChecked(not any(tab.isChecked() for tab in self.stage_buttons.values()))
        self.refresh_workflow()

    def refresh_workflow(self):
        case = self.case
        state = (self.busy, self.mesh is not None, self.surface_preview is not None,
                 self.geometry_dirty, len(case.supports) if case else 0,
                 len(case.surface_loads) + len(case.forces) if case else 0,
                 self.value("analysis"), bool(self.loaded or self.eigen_loaded),
                 self.cad_view.active, self.job_action, self.value("shape"), self.value("refine_region"),
                 self.inputs["body"].currentIndex(), self.inputs["body"].count(),
                 self.value("loadtype"), self.selected_region, self.toolbox.currentIndex(),
                 id(self.mesh), id(self.loaded), id(self.eigen_loaded), self.value("step"),
                 self.focus_action.isChecked())
        if state == self._workflow_state:
            return
        self._workflow_state = state
        refresh_panels(self, supports=state[4], loads=state[5])
        keys = ("busy", "has_mesh", "surface_only", "geometry_dirty", "supports", "loads", "analysis", "has_results")
        self.workflow_step = next_step(**dict(zip(keys, state)))
        if self.busy and self.job_action in {"mesh", "cad-inspect"}:
            title = "Generating volume mesh" if self.job_action == "mesh" else "Preparing CAD preview"
            self.workflow_step = WorkflowStep(title, "Follow the current stage below.", "Working…", "")
        elif self.cad_view.active and not self.busy:
            if self.inputs["body"].count() == 1:
                self.workflow_step = WorkflowStep("Surface preview", "A closed solid is required for meshing.",
                                                  "Review geometry", "Geometry")
            elif self.inputs["body"].currentIndex() == 0:
                self.workflow_step = WorkflowStep("CAD preview", "Click a solid to select it for meshing.",
                                                  "Select body", "Geometry")
            elif self.cad_view.matches(self.mesh) and not self.geometry_dirty:
                self.workflow_step = WorkflowStep("CAD preview", "Return to the structural mesh to inspect faces.",
                                                  "Show mesh", "mesh_view")
            else:
                self.workflow_step = WorkflowStep("CAD preview", "The selected solid is ready for volume meshing.",
                                                  "Mesh settings", "Volume mesh")
        elif self.workflow_step.panel == "Geometry and mesh":
            has_source = self.value("shape") in {"box", "cylinder"} or bool(self.value("step"))
            if has_source:
                self.workflow_step = WorkflowStep("Geometry and mesh", "Review geometry and set the mesh size.",
                                                  "Mesh settings", "Volume mesh")
        step = self.workflow_step
        self.workflow_title.setText(step.title)
        self.workflow_detail.setText(step.detail)
        self.next_button.setText(step.action)
        self.next_button.setEnabled(not self.busy)
        page = self.toolbox.itemText(self.toolbox.currentIndex())
        target = {"results": "5  Results", "Geometry and mesh": "Geometry"}.get(step.panel, step.panel)
        self.next_button.setVisible(self.busy or self.focus_action.isChecked() or target not in page)
        for action in self.navigation_actions:
            action.setEnabled(not self.busy)

    def show_setup_panel(self, name):
        if name == "Geometry and mesh":
            name = "Geometry"
        self.focus_action.setChecked(False)
        for index in range(self.toolbox.count()):
            if name in self.toolbox.itemText(index):
                if self.cad_view.surfaces and not self.busy:
                    if name == "Geometry" and not self.cad_view.active:
                        self.cad_view.style.setCurrentIndex(0)
                    elif (name in {"Loads and CFD", "Material, supports and loads", "Analysis and mode shapes", "5  Results"}
                          and self.cad_view.active and self.cad_view.matches(self.mesh)):
                        self.cad_view.style.setCurrentText("Structural mesh")
                self.toolbox.setCurrentIndex(index)
                self.sync_stage()
                self.toolbox.widget(index).setFocus()
                break

    def open_next_step(self):
        self.refresh_workflow()
        if self.busy:
            return
        if self.workflow_step.panel == "mesh_view":
            self.cad_view.style.setCurrentIndex(3)
        elif self.workflow_step.panel == "results":
            self.show_setup_panel("5  Results")
        else:
            self.show_setup_panel(self.workflow_step.panel)

    def open_workflow_browser(self):
        if not self.busy:
            WorkflowBrowser(self).exec()

    def open_whisper_exchange(self):
        if not self.busy:
            from .whisper_exchange_ui import WhisperExchangeDialog
            WhisperExchangeDialog(self).exec()
