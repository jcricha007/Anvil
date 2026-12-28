"""One part selector for the installed CAD, load preview and solved fields."""
import numpy as np
from PySide6 import QtCore, QtWidgets as Q

from .fitted_scene import vectors
from .solid_workspace_ui import label

FIELDS = {"Applied loads": ("applied", "#ffbb55"),
          "Reactions": ("reaction", "#72e3fa"),
          "Joint resultants": ("connectors", "#ef94db")}


def colour(role):
    if role in ("skin", "control_surface"):
        return "#8da4bd"
    if role in ("frame", "bulkhead"):
        return "#e5af58"
    if role in ("spar", "pin", "web"):
        return "#ee805e"
    return "#b090ef" if role == "hatch" else "#46afaf"


def geometry(window):
    import pyvista as pv
    plot = window.plot
    plot.clear()
    if not window.surfaces:
        return
    chosen = window.member.currentData()
    for part in window.kit["parts"]:
        name, role = part["name"], part["role"]
        if chosen and chosen != name:
            continue
        points = window.surfaces[name]
        mesh = pv.PolyData.from_regular_faces(points, np.arange(len(points)).reshape(-1, 3))
        transparent = not chosen and role in ("skin", "control_surface") and window.glass.isChecked()
        plot.add_mesh(mesh, color=colour(role), opacity=.19 if transparent else 1.,
                      show_edges=window.edges.isChecked(), edge_color="#172536", pickable=False, render=False)
    plot.add_axes()
    plot.render()


def arrows(plot, review, field, chosen):
    members = review["member_loads"]
    key, color = FIELDS[field]
    x = review["x"]
    ids = [i for name, r in members.items() if not chosen or name == chosen for i in r["fixed_sample"]]
    if ids:
        plot.add_points(x[ids], color="#55e6ad", point_size=7, render_points_as_spheres=True,
                        pickable=False, render=False)
    points, forces, scale = vectors(members, key, chosen)
    if chosen:
        b = next(b for b in review["bodies"] if b["name"] == chosen)
        x = x[b["start"]:b["end"]]
    if scale:
        length = .18*float(np.linalg.norm(np.ptp(x, axis=0)))
        plot.add_arrows(points, forces, mag=length/scale, color=color, lighting=False,
                        pickable=False, render=False)
    text = f"{field}    /    largest visible resultant {scale:.5g} N"
    if ids:
        text += "    /    green supports"
    plot.add_text(text, position="upper_left", font_size=9, color=color, render=False)


def _vector(v):
    return ", ".join(f"{a:.5g}" for a in v)


class AssemblyPage(Q.QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        box = Q.QVBoxLayout(self)
        self.summary = label("Open a connected HELIX assembly on Study.", "readout")
        box.addWidget(self.summary)
        tools = Q.QHBoxLayout()
        self.search = Q.QLineEdit()
        self.search.setPlaceholderText("Find a part or role")
        self.search.textChanged.connect(self.filter)
        tools.addWidget(self.search, 1)
        show = Q.QPushButton("Show all")
        show.clicked.connect(self.reset)
        tools.addWidget(show)
        box.addLayout(tools)
        self.tree = Q.QTreeWidget()
        self.tree.setRootIsDecorated(False)
        self.tree.setHeaderLabels(["Member", "Role", "Applied [N]"])
        self.tree.setAlternatingRowColors(True)
        self.tree.setColumnWidth(0, 184)
        self.tree.setColumnWidth(1, 86)
        self.tree.currentItemChanged.connect(self.select)
        box.addWidget(self.tree, 3)
        self.detail = Q.QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setPlaceholderText("Select a member to isolate its geometry and inspect its load path.")
        box.addWidget(self.detail, 2)
        self.rows = {}
        self.loads = {}

    def populate(self, loads=None):
        w = self.window
        self.loads = loads or {}
        self.tree.blockSignals(True)
        self.tree.clear()
        self.rows.clear()
        self.search.clear()
        for part in w.kit["parts"]:
            name = part["name"]
            row = self.loads.get(name)
            force = np.linalg.norm(row["applied"]["force_n"]) if row else None
            item = Q.QTreeWidgetItem([name, part["role"], f"{force:.5g}" if row else ""])
            item.setTextAlignment(2, QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
            self.tree.addTopLevelItem(item)
            self.rows[name] = item
        self.tree.blockSignals(False)
        stage = ("Verified solution" if w.review and w.review["solved"] else "Load preview" if w.review
                 else "HELIX surfaces" if w.surfaces else "Kit inventory")
        self.summary.setText(f"{stage}    /    {len(self.rows)} parts    /    {len(w.kit['contacts'])} planned joints")
        self.focus(None)

    def reset(self):
        self.search.clear()
        self.window.member.setCurrentIndex(0)

    def filter(self, query):
        for name, item in self.rows.items():
            item.setHidden(query.casefold() not in (name+" "+item.text(1)).casefold())

    def select(self, item, previous):
        if item is not None:
            if self.window.field.currentText().startswith("Pressure"):
                self.window.field.setCurrentIndex(0)
            self.window.member.setCurrentIndex(self.window.member.findData(item.text(0)))

    def focus(self, chosen):
        self.tree.blockSignals(True)
        self.tree.setCurrentItem(self.rows.get(chosen))
        self.tree.blockSignals(False)
        w = self.window
        if not chosen:
            self.detail.setPlainText(
                "Select a member to isolate it. Use the field selector below the aircraft to change views.\n\n"
                "Arrows show net member forces at the mesh node mean, scaled to the largest visible force. "
                "Green points sample restraints. Moments use the study origin." if self.loads else
                "Choose a part to inspect its material and planned connections. Preview installed loads on Study "
                "to see member resultants.")
            return
        part = next(p for p in w.kit["parts"] if p["name"] == chosen)
        lines = [chosen, "CAD volume [mm3]   "+format(part["volume_mm3"], ".6g")]
        row = self.loads.get(chosen)
        if row:
            lines.append(f'Fixed nodes   {row["fixed_count"]}')
            for title, (key, _) in FIELDS.items():
                if key in row:
                    lines.extend([title+" [N]   "+_vector(row[key]["force_n"]),
                                  "Moment [N m]   "+_vector(row[key]["moment_nm"])])
        if w.review:
            lines.append("Material   "+w.review["cards"][chosen]["name"])
            paths = w.review.get("paths")
            if paths:
                if chosen in paths["hops"]:
                    lines.append(f'Shortest connection count to support   {paths["hops"][chosen]}')
                if chosen in paths["single_neighbour"]:
                    lines.append("Only one adjacent member")
                if chosen in paths["check_restraint"]:
                    lines.append("Check rotational restraint")
            lines.append("Installed connections")
            for joint in w.review["joints"]:
                pair = (joint["a"], joint["b"])
                if chosen in pair or chosen in joint.get("members", {}):
                    lines.append(f'{joint["label"]} / {joint["kind"]}')
        else:
            lines.append("Source card   "+w.original.get(chosen, {}).get("name", "Unassigned"))
            lines.append("Planned contacts")
            lines.extend(j["id"] for j in w.kit["contacts"] if chosen in (j["a"], j["contact_body"]))
        self.detail.setPlainText("\n".join(lines))


def fit(window):
    """Use projected part extents so a swept wing fills a wide viewport."""
    plot = window.plot
    plot.reset_camera()
    if window.member.currentData() or (window.review is None and not window.surfaces):
        return
    points = window.review["x"] if window.review else np.concatenate(list(window.surfaces.values()))
    camera = plot.camera
    eye = np.asarray(camera.position)
    focus = np.asarray(camera.focal_point)
    direction = np.asarray(camera.direction)
    across = np.cross(direction, camera.up)
    across /= np.linalg.norm(across)
    up = np.cross(across, direction)
    basis = np.array([across, up])
    coords = (points-focus)@basis.T
    lo, hi = coords.min(axis=0), coords.max(axis=0)
    shift = ((hi+lo)*.5)@basis
    width, height = plot.window_size
    scale = max(hi[1]-lo[1], (hi[0]-lo[0])*height/max(width, 1))
    if scale > 0:
        camera.parallel_projection = True
        camera.focal_point = focus+shift
        camera.position = eye+shift
        camera.parallel_scale = .62*scale
        plot.reset_camera_clipping_range()
        plot.render()
