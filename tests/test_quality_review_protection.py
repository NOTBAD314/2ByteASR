"""Review cleanup must keep protected pronouns on the original fixture."""
from tests.test_proofread_controls import review


def test_cleanup_never_removes_protected_pronouns(review):
    w, p = review
    w.filter_buttons['suggested'].setChecked(True)
    w._apply_filter()
    w._batch_select_all()
    assert w._batch_selected == {'you', 'mixed'}
    for index, key in [(1, 'it'), (2, 'then')]:
        original = p.cues[index].text
        assert original.startswith(('它 它', '那 那'))
        assert not w._groups(w._by_id[key])
        w._by_id[key]['issues'][0].update(kind='stutter', default=True)
        w._toggle_issue(key, 0)
        assert p.cues[index].text == original
