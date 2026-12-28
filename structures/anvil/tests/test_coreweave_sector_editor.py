import os
import pytest

from test_coreweave_surface import SET, curved, skin
from oxcart_coreweave.sector_editor import FIELDS, build


def test_author_sector(curved):
    from anvil.coreweave_analysis import compute
    fields = {k:v for k,_,v in FIELDS}
    inputs = ["sector", "8 2", "", "0 0 .1", "0"]
    request = build("Skin", inputs, fields)
    raw = curved(SET)
    assert compute(raw,request)["map"]["summary"]["tip_m"][2]*1e6 == pytest.approx(56.88,abs=.01)
    with pytest.raises(ValueError):
        compute(raw, build("Skin",inputs,dict(fields,radius_m=".081")))
    if os.getenv("COREWEAVE_3D_TEST"):
        from oxcart_coreweave.sector_preview import qt, preview
        app = qt.QApplication.instance() or qt.QApplication([])
        dialog = preview(raw, request["setup"])
        try:
            dialog.show()
            app.processEvents()
            assert len(dialog.plot.renderers) == 2
        finally:
            dialog.plot.close()
            dialog.close()
