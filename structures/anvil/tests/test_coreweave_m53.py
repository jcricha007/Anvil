from hashlib import sha256
import json
from zipfile import ZipFile
import pytest
from anvil.coreweave_verification import specimen
from oxcart_coreweave.ply_book import book
from oxcart_coreweave.ply_regions import plan
from oxcart_coreweave.transitions import screen
from oxcart_coreweave.cutting import nest, packet


def test_nesting_and_audit_trail(tmp_path):
    raw = specimen()
    check = screen(raw, plan(raw), dict(max_drops=0, max_cluster=1, min_common_pct=100, cover=1,
                   min_spacing_mm=5, max_step_mm=.25, max_turn_deg=90, max_run=8))
    sheets = book(raw, check, 5)
    layout = nest(sheets, 215, 5, 5)
    roll, = layout["rolls"]
    assert roll["length_mm"] == pytest.approx(415)
    assert roll["utilization_pct"] == pytest.approx(100*80000/(415*215))
    for i, row in enumerate(roll["placements"]):
        a, b, c, d = row["bounds_mm"]
        assert 5 <= b < d <= 210 and 5 <= a < c <= 410
        for other in roll["placements"][:i]:
            x, y, u, v = other["bounds_mm"]
            assert min(u-a, v-b, c-x, d-y) <= -5
    output = tmp_path/"stock.zip"
    packet(sheets, layout, output)
    with ZipFile(output) as z:
        assert z.read("roll-001-mm.dxf").count(b"PLY_") == 4
        assert len(z.read("cut-list.csv").splitlines()) == 5
        assert z.read("review.html").count(b"<polygon ") == 4
        assert b"A / 1" in z.read("review.html")
        for name, pin in json.loads(z.read("checksums.json")).items():
            assert pin == sha256(z.read(name)).hexdigest()
    with pytest.raises(ValueError):
        nest(sheets, 109, 2, 5)
    sheets["sheets"][0]["material"]["revision"] = "2"
    assert len(nest(sheets, 215, 5, 5)["rolls"]) == 2
    with pytest.raises(ValueError):
        packet(sheets, layout, tmp_path/"stale.zip")


def test_carry_packet_as_opaque_evidence(tmp_path):
    from oxcart_coreweave.design_tree import package, unpack
    root = tmp_path/"evidence"
    root.mkdir()
    with ZipFile(root/"cutting.zip", "x") as output:
        output.writestr("nested.json", "{}")
    archive = tmp_path/"build.cwproj"
    package(archive, specimen(), folder=root)
    _, folder = unpack(archive, tmp_path)
    assert (folder/"cutting.zip").read_bytes() == (root/"cutting.zip").read_bytes()
    assert not (folder/"nested.json").exists()
