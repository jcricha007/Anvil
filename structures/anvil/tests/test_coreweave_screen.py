import tkinter as tk
from copy import deepcopy
import pytest

from test_coreweave_field import two_zone, sample
from anvil.coreweave_screen import screen, envelope, publish
from anvil.strength_models import PLANE_KEYS


def test_field_envelope(two_zone,tmp_path):
    from oxcart_coreweave.field_view import read_map
    a = sample(two_zone(),'A')
    base = screen(a)
    assert base['rows']['1']['utilization'] is None
    key = base['materials']['A']['m1']
    cards = {key:dict(kind='orthotropic_plane_stress',material_sha256=key,source='test',revision='1',
             environment=dict(temperature_k=300,condition='test'),units='Pa',qualification='unqualified',
             qualification_basis='fixture',values_pa=dict.fromkeys(PLANE_KEYS,5e6))}
    b = sample(two_zone(),'B')
    # A single 10 MPa demand among eight 2 MPa stations. Mean below 5 MPa.
    b['rows'][1]['loads'][0] = 10000.
    x,y = screen(a,cards),screen(b,cards)
    result = envelope([x,y])
    assert result == envelope([y,x])
    assert result['rows']['1']['station']==2 and result['rows']['1']['utilization']>1
    assert result['rows']['2']['case']=='A' and x['rows']['1']['utilization']<1
    with pytest.raises(ValueError):
        envelope([x,screen(b,cards,2)])
    path = tmp_path/'test.cwmap'
    publish(result,path)
    assert read_map(path)['rows']==result['rows']


def test_screen_ui(two_zone):
    from oxcart_coreweave.field_view import show
    from oxcart_coreweave.geometry_project import decode_project
    from oxcart_coreweave.geometry_workbench import GeometryWorkbench
    raw = two_zone()
    root = tk.Tk()
    root.withdraw()
    try:
        app = GeometryWorkbench(root)
        app.install_project(decode_project(raw))
        window = show(app,screen(sample(raw)))
        canvas = next(w for w in window.winfo_children() if isinstance(w,tk.Canvas))
        assert len(canvas.find_all())==4
    finally:
        root.destroy()
