import numpy as np
import pytest

Q=pytest.importorskip("PySide6.QtWidgets")
from anvil import surface_editor as ed
from anvil.surface_masks import Footprint
from anvil.fitted_thermal_check import slab

PLANE=dict(member="Slab",normal="+Z",position_mm=10.,ambient_k=300.,film_w_m2k=50.,emissivity=0.)


@pytest.mark.parametrize("key,data",[
    ("footprints",dict(mark=dict(member="A",normal="+X",plane_mm=5.,lower_mm=[0.,0.],
                                upper_mm=[1.,2.],tolerance_fraction=.001))),
    ("face_patches",dict(pin=dict(centre_mm=[1.,2.,3.],normal_a="-Y",radii_mm=[1.,2.],divisions=8))),
    ("surfaces",[PLANE]),
    ("readings",[dict(sensor="T",member="Skin",point_mm=[1.,0.,0.],step=1,
                      temperature_k=320.,uncertainty_k=.2)])])
def test_edit(key,data):
    app=Q.QApplication.instance() or Q.QApplication([])
    dialog=ed.Rows(None,key,data)
    assert dialog.values()==data
    dialog.add([])
    with pytest.raises(ValueError):
        dialog.values()
    dialog.close()
    app.processEvents()


def test_missing_area_and_outline():
    f=Footprint(member="A",normal="-Y",plane_mm=4,lower_mm=[0,0],upper_mm=[3,5])
    xyz=ed.outline(f)
    assert np.allclose(xyz[:,1],.004) and np.allclose(xyz[0],xyz[-1])
    with pytest.raises(ValueError):
        ed.pack("footprints",[["a","A","+X","1","0","0","0","5",".001"]])


@pytest.mark.parametrize("order",[4,10])
def test_exposed_area(order):
    view=slab(order)
    x,t=view["x"],view["cells"]
    bodies=view["preview"]["data"]["bodies"]+[dict(name="cover",first=len(t),stop=2*len(t))]
    review=dict(bodies=bodies,x=np.vstack([x,x+[.005,0.,.01]]),cells=np.vstack([t,t+len(x)]))
    tri,area=ed.film_geometry(review,[PLANE],{})
    a,b,c=tri.transpose(1,0,2)
    assert np.linalg.norm(np.cross(b-a,c-a),axis=1).sum()*5.e5==pytest.approx(area)
    assert area==pytest.approx(50.)
