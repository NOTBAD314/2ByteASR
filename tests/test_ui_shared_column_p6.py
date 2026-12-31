"""An insertion may restore a known immutable ID column, never a row or an index."""
from weakref import ref

import pytest

from tests.test_ui_identities_p6 import document
from twobyteasr.projects.accepted_caption_order import AcceptedOrder
from twobyteasr.timeline.caption_revision import editable
from twobyteasr.timeline.managed_caption_fields import with_rows
from twobyteasr.timeline.native_projection import _caption_view


def cycle(source, key):
    identities = source.identities()
    tree = source.tree
    row = tree.get_by_id(key)
    frame = dict(row.to_dict(), _track=row.speaker_id, _receipt=source.row_state(key)[0])
    cut, _ = _caption_view(source, {key: (frame, None)}, (2000, -2000))
    assert key not in {k for k, _ in cut.identities()}
    patch = {}
    if tree.original_order is not None:
        loan = AcceptedOrder(ref(source), 'parent', 'cut', 0, 1, tree.original_order,
                             tree.original_ranks, identities)
        patch.update(order_from='parent', _accepted_order=loan, reverse=True)
    restored, _ = _caption_view(cut, {key: (None, frame)}, (0, 2000), patch)
    assert restored.identities() == identities
    return restored


def time_column(root):
    return root.identities() if root.tree.original_order is None else vars(root)['_time_identities']


@pytest.mark.parametrize('mode', ['sorted', 'ties'])
@pytest.mark.parametrize('enabled', [False, True])
def test_repeated_returns_share_only_the_exact_opening_column(monkeypatch, mode, enabled):
    monkeypatch.setenv('TWOBYTE_QUERY_SHARE_IDS', '1' if enabled else '0')
    root, file_order, by_time = document(monkeypatch, mode=mode)
    assert root.identities() == file_order
    opening = time_column(root)
    now = root
    for index in (0, 80, -1, 40):
        now = cycle(now, by_time[index][0])
        column = time_column(now)
        assert column == by_time
        assert (column is opening) == enabled
        assert now.identities() == file_order
        assert tuple((row.id, row.speaker_id) for row in now.tree.from_rank(0)) == column


@pytest.mark.parametrize('variant', ['speaker', 'order', 'text'])
def test_same_size_does_not_imply_same_order_or_speaker(monkeypatch, variant):
    monkeypatch.setenv('TWOBYTE_QUERY_SHARE_IDS', '1')
    root, _, chronological = document(monkeypatch)
    original = time_column(root)
    cue = editable(root.tree.get_by_id(chronological[1][0]))
    if variant == 'speaker':
        cue.speaker_id = 'B' if cue.speaker_id == 'S00' else 'S00'
    elif variant == 'order':
        cue.start_ms, cue.end_ms = 120000, 121000
    else:
        cue.text = 'independent edit'
    changed = with_rows(root, [cue]).seal()
    restored = cycle(changed, chronological[-1][0])
    expected = tuple((r.id, r.speaker_id) for r in changed.tree.from_rank(0))
    assert time_column(restored) == expected
    assert (time_column(restored) is original) == (variant == 'text')
    assert restored.tree.get_by_id(cue.id).text == cue.text
    assert root.tree.get_by_id(cue.id).text != 'independent edit'


def test_two_projects_with_the_same_names_never_borrow_columns(monkeypatch):
    monkeypatch.setenv('TWOBYTE_QUERY_SHARE_IDS', '1')
    first, _, order = document(monkeypatch)
    other, _, _ = document(monkeypatch)
    assert time_column(first) == time_column(other)
    restored = cycle(other, order[0][0])
    assert time_column(restored) is time_column(other)
    assert time_column(restored) is not time_column(first)
