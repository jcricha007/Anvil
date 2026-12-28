from pathlib import Path
import sys
import pytest
from anvil.composite_laminate_archives import save_laminate_run
from anvil.composite_laminate_documents import request_from_document
from anvil.composite_laminate_zones import zone_draft
from anvil.coreweave_review import publish, review, replay_packet


@pytest.fixture
def skin(monkeypatch):
    root = Path(__file__).resolve().parents[3]/'software/coreweave'
    monkeypatch.syspath_prepend(str(root))
    draft = zone_draft((root/'examples/planar_skin.cwgeom').read_bytes(), 'Skin')
    draft['loads'] = ['1000','0','-50','0','1','0']
    return request_from_document(draft)


def test_portable_checked_faces(skin, tmp_path):
    folder = save_laminate_run(skin, tmp_path)
    packet = tmp_path/'review.cwrun'
    checked = publish(folder, packet, 'Cruise')
    moved = packet.rename(tmp_path/'relocated.cwrun')
    assert review(moved) == review(folder, 'Cruise')
    assert len(checked['rows']) == 16 and not checked['variant']
    assert checked['rows'][0]['stress_pa'][0] == pytest.approx(7029859.76544)
    assert checked['rows'][0]['ply_id'] == skin.origin.section.plies[0].ply_id
    assert checked['assessment'] is None
    with pytest.raises(FileExistsError):
        publish(folder, moved)
    with pytest.raises(ValueError):
        replay_packet(moved.read_bytes()[:100])
    (folder/'result.json').write_bytes(b'{}')
    with pytest.raises(ValueError):
        review(folder)


@pytest.mark.parametrize('field', ['angle','material','order','thickness'])
def test_variants_do_not_inherit_source_ids(skin, tmp_path, field):
    if field == 'angle':
        skin.plies[0].angle_deg = 13
    elif field == 'material':
        skin.materials['m1'].e1_pa *= 1.1
    elif field == 'order':
        skin.plies[0], skin.plies[1] = skin.plies[1], skin.plies[0]
    else:
        skin.plies[0].thickness_m *= 1.1
    result = review(save_laminate_run(skin, tmp_path))
    assert result['variant'] and all(r['ply_id'] is None for r in result['rows'])


def test_case_revision_is_not_display_name(skin, tmp_path):
    def run():
        return review(save_laminate_run(skin, tmp_path), 'Cruise')
    old = run()
    skin.name = 'Different label'
    assert run()['load_revision'] == old['load_revision']
    skin.moment_n = (0, -1, 0)
    assert run()['load_revision'] != old['load_revision']
