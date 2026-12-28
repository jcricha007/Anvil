from zipfile import ZipFile
import pytest
from anvil.coreweave_verification import specimen
from oxcart_coreweave.geometry_project import decode_project, encode_project
from oxcart_coreweave.ply_regions import plan
from oxcart_coreweave.transitions import screen
from oxcart_coreweave.ply_book import book, export_book


def test_physical_drop(tmp_path):
    p = decode_project(specimen())
    p.layups["B"]["plies"].pop(1)
    p.identities["B"]["plies"].pop(1)
    raw = encode_project(p)
    review = screen(raw, plan(raw, [[[1, 1], [3, 2], [4, 3]]]),
        dict(max_drops=1, max_cluster=1, min_common_pct=75, cover=1,
             min_spacing_mm=5, max_step_mm=.25, max_turn_deg=45, max_run=4))
    report = book(raw, review, 5)
    drop, = [s for s in report["sheets"] if s["drops"]]
    assert drop["area_mm2"] == pytest.approx(9000)
    assert drop["drops"][0]["ply"] == 2
    path = tmp_path/"book.zip"
    export_book(report, path)
    with ZipFile(path) as archive:
        assert len(archive.namelist()) == 6
        assert len(archive.read("schedule.csv").splitlines()) == 8
    for pitch in (2, 50):
        with pytest.raises(ValueError):
            book(raw, review, pitch)
