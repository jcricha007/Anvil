from copy import deepcopy

import numpy as np
import pytest

from anvil.coreweave_analysis import receipt, save
from anvil.coreweave_pressure import bind
from test_coreweave_pressure import patch, UNLOADED, two_zone


def make_study(root, raw):
    from oxcart_coreweave.analysis_study import Study
    root.mkdir()
    study = Study(root/"index.cwstudy")
    for sign in (-1, 1):
        name = f"load {sign}"
        path = root/name
        save(raw, dict(case=name, setup=bind(UNLOADED, patch(sign)), policy={}), path)
        study.add(path, receipt(path), name)
    study.save()
    return study.path


def test_governing_and_difference(tmp_path, two_zone):
    from oxcart_coreweave.workspace_cases import selected, differences, envelope
    from oxcart_coreweave.workspace_evidence import source
    first, cases, _ = selected(make_study(tmp_path/"a", two_zone(angles=(0, 0))))
    second, _, _ = selected(make_study(tmp_path/"b", two_zone(angles=(90, 0))))
    winners = first.report["rows"]
    assert winners["1"]["case"] != winners["4"]["case"]
    for eid, row in winners.items():
        assert row == cases[row["case"]].report["rows"][eid]
        assert row["ply_id"] in source(first, int(eid))
    diff, changes = differences(second, first)
    assert np.any(diff != 0) and len(changes) == len(winners)
    assert envelope(list(reversed(list(cases.values())))).report == first.report
    a, b = list(cases.values())
    tied = deepcopy(a)
    tied.request["case"] = "ZZ"
    assert envelope([tied, a]).report["rows"] == a.report["rows"]
    with pytest.raises(ValueError):
        differences(envelope([a]), first)
    with pytest.raises(ValueError):
        envelope([a, a])
    for change in ("nx", "policy", "zone"):
        bad = deepcopy(b)
        if change == "nx":
            bad.request["setup"]["nx"] += 1
        elif change == "policy":
            bad.request["policy"]["factor"] = 2
        else:
            bad.report["rows"]["1"]["zone_id"] = "unknown"
        with pytest.raises(ValueError):
            envelope([a, bad])


def test_deformed_and_envelope_views(tmp_path, two_zone):
    import os
    if not os.getenv("COREWEAVE_3D_TEST"):
        pytest.skip("Native 3D runtime required")
    from PySide6.QtWidgets import QApplication
    from oxcart_coreweave.viewport import Workspace
    from oxcart_coreweave.workspace_cases import displaced
    app = QApplication.instance() or QApplication([])
    raw = two_zone(angles=(0, 0))
    view = Workspace(raw, lambda _: None)
    view.show()
    try:
        overlay = view.overlay
        overlay.study(make_study(tmp_path/"current", raw))
        overlay.study(make_study(tmp_path/"base", two_zone()), True)
        table = overlay.table()
        assert table.rowCount() == 4 and "unassessed" in table.item(0,5).text()
        table.cellDoubleClicked.emit(1, 0)
        assert overlay.shown is overlay.baseline and "Ply ID" in overlay.detail.text()
        overlay.cases.setCurrentIndex(0)
        overlay.mode.setCurrentIndex(3)
        overlay.pick(0)
        assert "Baseline" in overlay.detail.text() and not overlay.scale.isEnabled()
        with pytest.raises(ValueError):
            displaced(overlay.panel, 1)
        overlay.cases.setCurrentIndex(1)
        overlay.scale.setValue(10)
        assert not np.allclose(overlay.shapes, overlay.panel.quads)
        assert "reference" in view.plot.renderer.actors
        bad = deepcopy(overlay.panel)
        bad.report["translations_m"].pop()
        with pytest.raises(ValueError):
            displaced(bad, 1)
    finally:
        view.close()
        app.processEvents()
