import shutil
import pytest
from anvil.composite_laminate_archives import save_laminate_run
from anvil.coreweave_review import review
from test_coreweave_review import skin


def test_relocated_history_and_relink(skin, tmp_path):
    from oxcart_coreweave.analysis_study import Study
    root = tmp_path/'study'
    first = save_laminate_run(skin, root)
    study = Study(root/'index.cwstudy')
    keys = [study.add(first, review(first), f'Case {i}') for i in range(30)]
    assert len(set(keys)) == 30
    case = study.data['revisions'][keys[0]]['case']
    skin.moment_n = (1,2,3)
    second = save_laminate_run(skin, root)
    new = study.add(second, review(second), 'Load', case)
    assert not study.checked(new, review)[1]['selected']
    study.choose(new)
    study.save()
    moved = tmp_path/'moved'
    shutil.copytree(root, moved)
    other = Study(moved/'index.cwstudy')
    old = other.checked(keys[0], review)[1]
    assert not old['selected'] and other.data['cases'][case]['selected'] == new
    assert len(other.active(review)) == 30
    with pytest.raises(ValueError, match='changed'):
        other.checked(new, review, moved/first.name)
    replacement = moved/'relinked'
    shutil.copytree(moved/second.name, replacement)
    other.checked(new, review, replacement)
    other.save()
    (replacement/'result.json').write_bytes(b'{}')
    with pytest.raises(ValueError):
        other.active(review)
    with pytest.raises(ValueError):
        other.resolve('../unsafe')


def test_changed_assessment_is_not_the_selected_revision(skin, tmp_path):
    from oxcart_coreweave.analysis_study import Study
    path = save_laminate_run(skin, tmp_path)
    record = review(path)
    study = Study(tmp_path/'a.cwstudy')
    key = study.add(path, record, 'Baseline')
    for field in ('assessment','mapping','geometry','schedule','axes','request','load_revision'):
        with pytest.raises(ValueError, match='changed'):
            study.checked(key, lambda p: dict(record, **{field:'changed'}))
    study.data['revisions'][key]['binding']['geometry'] = 'modified'
    with pytest.raises(ValueError):
        study.save()
