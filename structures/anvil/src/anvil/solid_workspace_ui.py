"""Shared layout components for the ANVIL 3D window."""
from pathlib import Path

from PySide6 import QtCore, QtWidgets as Q


# The viewport and its OpenGL context must stay in the original widget tree.
WORKBENCH_STYLE = """
QFrame#workflowBanner {background: #1d1e20; border: 0; border-radius: 0;}
QLabel#workflowHeading {color: #ffb270; font-size: 13px;}
QLabel#workflowDetail, QLabel#hint {color: #bbbfc4;}
QLabel#sectionTitle {color: #ffb270; font-size: 12px; font-weight: 600; padding: 5px 0 1px;}
QLabel#readout {color: #a8e0db; background: #172120; padding: 9px; font-size: 13px;}
QToolBar#stageBar {background: #161719; padding: 3px; spacing: 3px;}
QToolBar#stageBar QToolButton {background: transparent; border: none; padding: 7px 9px;}
QToolBar#stageBar QToolButton#more {padding-right: 17px;}
QToolBar#stageBar QToolButton:hover {background: #313236;}
QToolBar#stageBar QToolButton:checked {background: #3a2b22; color: #ffb270;}
QToolBar#stageBar QToolButton#stage {font-weight: 600; border-bottom: 2px solid transparent;}
QToolBar#stageBar QToolButton#stage:checked {border-bottom-color: #ffad66;}
QToolBar#stageBar QToolButton:focus {border-bottom: 2px solid #f5cca6;}
QToolBar#stageBar QToolButton:disabled {color: #999;}
QPushButton {background: #222427; border: 1px solid #46484b; border-radius: 3px; padding: 5px 9px;}
QPushButton:hover {background: #37383b; border-color: #ac8465;}
QPushButton:checked {background: #3a2b22; border-color: #b37749;}
QPushButton#primary {background: #ffad66; color: #1a1512; font-weight: 600; border-color: #ffad66;}
QPushButton#primary:hover {background: #ffc28c;}
QPushButton:disabled, QPushButton#primary:disabled {background: #222; color: #929292; border-color: #393939;}
QPushButton:focus, QComboBox:focus, QLineEdit:focus {border: 1px solid #ffad66;}
QPushButton#drawer {text-align: left; padding: 5px 8px; background: #1b1c1e;}
QPushButton#drawer:checked {color: #ffb270;}
QScrollArea {border: 0;}
QSplitter::handle:horizontal {background: #333538; width: 2px;}
QSplitter::handle:horizontal:hover {background: #ffad66;}
QLineEdit, QComboBox, QDoubleSpinBox {padding: 4px; border-radius: 2px; border-color: #48494c;}
QStatusBar {background: #18191b; color: #d6d8db;}
QStatusBar::item {border: 0;}
QLabel#viewCaption {color: #bbc1c6; padding: 3px 0;}
"""


def label(text, name="hint"):
    widget = Q.QLabel(text)
    widget.setObjectName(name)
    widget.setTextFormat(QtCore.Qt.PlainText)
    widget.setWordWrap(name != "sectionTitle")
    return widget


def section(form, title):
    heading = label(title, "sectionTitle")
    form.addRow(heading)
    return heading


def button(window, text, method, *, primary=False):
    widget = Q.QPushButton(text)
    if primary:
        widget.setObjectName("primary")
    widget.clicked.connect(method)
    window.controls.append(widget)
    return widget


def actions(window, form, *items):
    row = Q.QWidget()
    layout = Q.QHBoxLayout(row)
    layout.setContentsMargins(0, 0, 0, 0)
    for text, method in items:
        layout.addWidget(button(window, text, method), 1)
    form.addRow(row)
    return row


def path_field(window, form, name, key, choose, value="", browse="Browse…"):
    row = Q.QWidget()
    layout = Q.QHBoxLayout(row)
    layout.setContentsMargins(0, 0, 0, 0)
    entry = Q.QLineEdit(value)
    entry.setAccessibleName(name)
    entry.setToolTip(value)
    entry.textChanged.connect(entry.setToolTip)
    layout.addWidget(entry, 1)
    window.inputs[key] = entry
    window.controls.append(entry)
    select = button(window, browse, choose)
    select.setAccessibleName("Choose " + name)
    layout.addWidget(select)
    form.addRow(name, row)
    return row


def disclosure(title, content):
    toggle = Q.QPushButton()
    toggle.setObjectName("drawer")
    toggle.setCheckable(True)
    toggle.setAccessibleName(title)

    def show(checked):
        toggle.setText(("▾  " if checked else "▸  ") + title)
        content.setVisible(checked)

    toggle.toggled.connect(show)
    show(False)
    return toggle


def count_label(count, noun):
    return f"{count:,} {noun}" + ("" if count == 1 else "s")


def refresh_panels(w, *, supports, loads):
    """Update visibility and labels only after a relevant change in the workbench."""
    mesh = w.mesh
    cad = w.cad_view.active
    showing_mesh = mesh is not None and not cad and w.surface_preview is None
    ready = showing_mesh and not w.geometry_dirty
    static = bool(w.loaded) and ready
    modes = bool(w.eigen_loaded) and ready
    w.tree_toggle.setVisible(showing_mesh)
    w.tree.setVisible(showing_mesh and w.tree_toggle.isChecked())
    w.view_space.setVisible(showing_mesh and not static)
    w.field.setVisible(static)
    w.mode.setVisible(showing_mesh)
    w.edges.setVisible(showing_mesh)
    w.boundaries.setVisible(showing_mesh and not modes)
    w.cancel_mesh_button.setVisible(w.busy and w.mesh_cancel is not None)

    shape = w.value("shape")
    uses_cad = shape in {"step", "iges", "brep"}
    fields = {"box": ("length", "width", "height"), "cylinder": ("length", "radius")}
    for key in ("length", "width", "height", "radius"):
        w.geometry_form.setRowVisible(w.inputs[key], key in fields.get(shape, ()))
    w.geometry_form.setRowVisible(w.primitive_button, not uses_cad)
    for widget in (w.cad_path_row, w.inputs["units"], w.inputs["body"],
                   w.heal_cad, w.inspect_button, w.body_title):
        w.geometry_form.setRowVisible(widget, uses_cad)
    w.mesh_form.setRowVisible(w.inputs["cad_mesh_profile"], uses_cad)
    w.mesh_form.setRowVisible(w.profile_note, uses_cad)
    refine = w.value("refine_region") != "Off"
    w.mesh_form.setRowVisible(w.inputs["refine_region"], shape == "box" or refine)
    for key in ("fine_size", "refine_depth"):
        w.mesh_form.setRowVisible(w.inputs[key], refine)

    can_mesh = True
    target = shape.capitalize()
    if uses_cad:
        source = Path(w.value("step")).name
        body = w.inputs["body"].currentIndex()
        can_mesh = bool(source) and (not w.cad_view.surfaces or body > 0)
        selection = f"Body {body}" if body > 0 else w.value("body")
        target = f"{source}\n{selection}" if source else "Choose a CAD file in Geometry."
    w.mesh_target.setText(target)
    w.generate_button.setEnabled(not w.busy and can_mesh)
    w.quality_button.setEnabled(not w.busy and mesh is not None and not w.geometry_dirty)

    pressure = w.value("loadtype") == "Inward pressure"
    for key in ("fx", "fy", "fz", "pressure"):
        w.setup_form.setRowVisible(w.inputs[key], (key == "pressure") == pressure)
    for widget in (w.fix_button, w.load_button):
        widget.setEnabled(not w.busy and ready and bool(w.selected_region))

    analysis = w.value("analysis")
    modal = analysis == "Modal"
    eigen = modal or analysis == "Linear buckling"
    w.solve_form.setRowVisible(w.inputs["eigenmodes"], eigen)
    w.solve_form.setRowVisible(w.inputs["eigentimeout"], eigen)
    w.solve_form.setRowVisible(w.inputs["density"], modal)
    w.solve_form.setRowVisible(w.modal_clear, modal and loads > 0)
    w.solve_form.setRowVisible(w.nonlinear_link, analysis == "Nonlinear static")
    if ready:
        assignment = f"{count_label(supports, 'restrained node')}    ·    {count_label(loads, 'load')}"
        nodes = count_label(len(mesh.nodes), "node")
        elements = count_label(len(mesh.tetrahedra), "element")
        summary = f"{nodes}    ·    {elements}\n{assignment}"
    elif mesh is not None and w.geometry_dirty:
        summary = assignment = "Geometry changed. Generate a new mesh."
    elif cad and mesh is not None:
        summary = assignment = "Switch to Structural mesh to edit assignments."
    else:
        summary = assignment = "Generate or import a volume mesh first."
    w.assignment_summary.setText(assignment)
    w.solve_summary.setText(summary)
    w.solve_button.setText("Run " + analysis.lower() + " analysis")
    w.solve_button.setEnabled(not w.busy and ready and not (modal and loads))
    if not ready:
        hint = ""
    elif modal and loads:
        hint = "Remove loads before running a modal analysis."
    elif not supports:
        hint = "Review the restraints in Setup before solving."
    elif not modal and not loads:
        hint = "No loads assigned. Review the load case in Setup."
    else:
        hint = "The solver will validate the case when the run starts."
    w.solve_hint.setText(hint)
    w.solve_form.setRowVisible(w.solve_hint, bool(hint))

    if static:
        result = w.static_summary
    elif modes:
        result = f"{analysis}    ·    " + count_label(w.inputs["eigenmode"].count(), "mode")
    elif analysis == "Nonlinear static":
        result = "Open a checked nonlinear run to review increments and export results."
    else:
        result = "Run an analysis or open a checked run to review results."
    w.result_summary.setText(result)
    for widget in (w.static_heading, w.undeformed, w.deformation):
        w.result_form.setRowVisible(widget, static)
    w.result_form.setRowVisible(w.cfd_pressure, static and bool(w.loaded.get("pressure")))
    for widget in (w.mode_heading, w.inputs["eigenmode"], w.inputs["eigencomponent"],
                   w.eigen_amplitude, w.eigen_animate, w.mode_note):
        w.result_form.setRowVisible(widget, modes)
    w.result_form.setRowVisible(w.modal_review, modes and modal)
    w.result_form.setRowVisible(w.export_row, static or modes)
