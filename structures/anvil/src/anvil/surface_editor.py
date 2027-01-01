"""Typed editors preserve the existing portable JSON study format."""
import json
from PySide6 import QtGui, QtWidgets as Q

NORMALS = ("+X","-X","+Y","-Y","+Z","-Z")
COLUMNS = {
    "face_patches": ["Joint","Normal A","X [mm]","Y [mm]","Z [mm]","Shape",
                     "Width / inner R [mm]","Height / outer R [mm]","Divisions"],
    "footprints": ["Marker","Member","Normal","Plane [mm]","Low U [mm]","Low V [mm]",
                   "High U [mm]","High V [mm]","Tolerance fraction"],
    "surfaces": ["Member","Normal","Position [mm]","Ambient [K]","Film [W/m2/K]","Emissivity"],
    "readings": ["Sensor","Member","X [mm]","Y [mm]","Z [mm]","Step","Temperature [K]","Uncertainty [K]"]
}


def unpack(name, data):
    if name=="face_patches":
        for k,r in data.items():
            shape = "rectangle_mm" if r.get("rectangle_mm") else "radii_mm"
            yield [k,r["normal_a"],*r["centre_mm"],shape,*r[shape],r.get("divisions",12)]
    elif name=="footprints":
        for k,r in data.items():
            yield [k,r["member"],r["normal"],r["plane_mm"],*r["lower_mm"],*r["upper_mm"],
                   r.get("tolerance_fraction",1.e-5)]
    elif name=="surfaces":
        for r in data:
            yield [r["member"],r["normal"],r["position_mm"],r["ambient_k"],r["film_w_m2k"],r["emissivity"]]
    else:
        for r in data:
            yield [r["sensor"],r["member"],*r["point_mm"],r["step"],r["temperature_k"],r["uncertainty_k"]]


def pack(name, rows):
    from .fitted_case import FacePatch
    from .fitted_environment import Surface
    from .surface_masks import Footprint, check_regions
    from .thermal_measurements import Reading
    result = {} if name in ("face_patches","footprints") else []
    for r in rows:
        if not all(r):
            raise ValueError("Complete all fields or remove the row.")
        if name=="face_patches":
            value = FacePatch(centre_mm=r[2:5],normal_a=r[1],divisions=int(r[8]),**{r[5]:r[6:8]})
        elif name=="footprints":
            value = Footprint(member=r[1],normal=r[2],plane_mm=r[3],lower_mm=r[4:6],
                              upper_mm=r[6:8],tolerance_fraction=r[8])
            if any(a>=b for a,b in zip(value.lower_mm,value.upper_mm)):
                raise ValueError("Upper footprint coordinates must exceed lower ones.")
        elif name=="surfaces":
            value = Surface(member=r[0],normal=r[1],position_mm=r[2],ambient_k=r[3],
                            film_w_m2k=r[4],emissivity=r[5])
        else:
            value = Reading(sensor=r[0],member=r[1],point_mm=r[2:5],step=int(r[5]),
                            temperature_k=r[6],uncertainty_k=r[7])
        if isinstance(result,dict):
            if r[0] in result:
                raise ValueError("Repeated marker or joint.")
            result[r[0]]=value
        else:
            result.append(value.model_dump(mode="json"))
    if name=="footprints":
        check_regions(result,list(result))
    if isinstance(result,dict):
        return {k:v.model_dump(mode="json",exclude_none=True) for k,v in result.items()}
    return result


class Rows(Q.QDialog):
    def __init__(self, parent, name, data):
        super().__init__(parent)
        self.name=name
        self.setWindowTitle("Edit "+name.replace("_"," "))
        self.resize(960,340)
        layout=Q.QVBoxLayout(self)
        if name=="footprints":
            layout.addWidget(Q.QLabel("U and V follow XYZ order with the normal axis removed."))
        table=self.table=Q.QTableWidget(0,len(COLUMNS[name]))
        table.setHorizontalHeaderLabels(COLUMNS[name])
        table.horizontalHeader().setMinimumSectionSize(104)
        layout.addWidget(table)
        controls=Q.QDialogButtonBox(Q.QDialogButtonBox.Ok|Q.QDialogButtonBox.Cancel)
        controls.addButton("Add",Q.QDialogButtonBox.ActionRole).clicked.connect(lambda:self.add([]))
        controls.addButton("Remove",Q.QDialogButtonBox.ActionRole).clicked.connect(
            lambda:table.removeRow(table.currentRow()))
        controls.accepted.connect(self.apply)
        controls.rejected.connect(self.reject)
        layout.addWidget(controls)
        for row in unpack(name,data):
            self.add(row)
        table.resizeColumnsToContents()

    def add(self,row):
        i=self.table.rowCount()
        self.table.insertRow(i)
        for j,key in enumerate(COLUMNS[self.name]):
            v = str(row[j]) if row and row[j] is not None else ""
            if key.startswith("Normal") or key=="Shape":
                field=Q.QComboBox()
                field.addItems(NORMALS if key!="Shape" else ("rectangle_mm","radii_mm"))
                if v and field.findText(v)<0:
                    raise ValueError("Invalid "+key)
                if v:
                    field.setCurrentText(v)
            else:
                field=Q.QLineEdit(v)
                if key in ("Step","Divisions"):
                    field.setValidator(QtGui.QIntValidator(0,1000000,field))
                    if not v:
                        field.setText("0" if key=="Step" else "12")
                elif key not in ("Member","Marker","Joint","Sensor"):
                    field.setValidator(QtGui.QDoubleValidator(field))
                    if key=="Tolerance fraction" and not v:
                        field.setText("1e-5")
            self.table.setCellWidget(i,j,field)

    def values(self):
        def read(field):
            return field.currentText() if isinstance(field,Q.QComboBox) else field.text().strip()
        return pack(self.name,[[read(self.table.cellWidget(i,j)) for j in range(self.table.columnCount())]
                               for i in range(self.table.rowCount())])

    def apply(self):
        try:
            self.output=self.values()
        except (TypeError,ValueError) as exc:
            Q.QMessageBox.warning(self,"Check values",str(exc)[:500])
            return
        self.accept()


def button(parent,name,editor):
    btn=Q.QPushButton("Edit "+name.replace("_"," ")+" in table")
    def edit():
        try:
            dialog=Rows(parent,name,json.loads(editor.toPlainText()))
            if dialog.exec():
                editor.setPlainText(json.dumps(dialog.output,indent=2))
            dialog.deleteLater()
        except (TypeError,AttributeError,IndexError,ValueError,KeyError) as exc:
            Q.QMessageBox.warning(parent,"Check source JSON",str(exc)[:500])
    btn.clicked.connect(edit)
    return btn

def outline(region):
    import numpy as np
    axis="XYZ".index(region.normal[1])
    a,b=region.lower_mm
    c,d=region.upper_mm
    uv=np.asarray([[a,b],[c,b],[c,d],[a,d],[a,b]],float)
    return np.insert(uv,axis,region.plane_mm,axis=1)*.001


def film_geometry(review, specs, sinks):
    from types import SimpleNamespace
    import numpy as np
    from .fitted_environment import Surface, surfaces
    cfg=SimpleNamespace(surfaces=[Surface.model_validate(v) for v in specs],sink_k=sinks)
    if not cfg.surfaces:
        raise ValueError("Add a surface before previewing.")
    view=dict(x=review["x"],cells=review["cells"],preview=dict(data=dict(bodies=review["bodies"])))
    triangles=[]
    rows=surfaces(view,cfg,preview=triangles)
    return np.concatenate(triangles),float(sum(a.sum() for _,_,a in rows)*1.e6)


def show_film(tab):
    import numpy as np
    import pyvista as pv
    host=tab.host
    try:
        tri,area=film_geometry(tab.review,tab.fields["surfaces"](),tab.fields["sink_k"]())
        grid=pv.PolyData.from_regular_faces(tri.reshape(-1,3),np.arange(tri.size//3).reshape(-1,3))
        host.field.setCurrentIndex(0)
        host.member.setCurrentIndex(0)
        host.paint()
        host.plot.add_mesh(grid,color="#f4a541",show_edges=True,name="film-preview",pickable=False)
        tab.has_film=True
        host.status.setText(f"Exposed thermal area {area:.6g} mm^2 in orange")
    except (ValueError,TypeError,KeyError,IndexError) as exc:
        host.status.setText("Check the thermal planes / "+str(exc)[:300])
