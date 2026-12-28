import os
import numpy as np
import pytest
from test_coreweave_pressure import patch, UNLOADED
from anvil.coreweave_pressure import bind, transfer


@pytest.mark.skipif(not os.getenv("COREWEAVE_3D_TEST"), reason="Needs native Qt")
def test_review():
    from oxcart_coreweave.workspace_pressure import PressureReview, qt
    app = qt.QApplication.instance() or qt.QApplication([])
    packet = patch(1)
    dialog = PressureReview(bind(UNLOADED, packet), transfer(UNLOADED,packet)[1])
    try:
        dialog.show()
        app.processEvents()
        assert dialog.actor is not None and set(sum(dialog.links, [])) == set(range(1,13))
        np.testing.assert_allclose(dialog.dst.cell_data["Mean Pa"], [4,8,12,16]*3)
        assert all(n[2] > .99 for n in dialog.src.cell_normals)
        dialog.source.setChecked(False)
        assert dialog.actor is None
        dialog.reject()
    finally:
        dialog.plot.close()
        dialog.close()
