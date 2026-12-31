"""Reuse immutable ID/speaker pairs, never another document or order."""
from dataclasses import replace
from fractions import Fraction

import pytest

from tests.test_query_projection_p5 import movie
from twobyteasr.projects.document_read import published_root
from twobyteasr.projects.save_ownership import bind_studio_reader, own_loaded_project
from twobyteasr.projects.studio_project import SubtitleProject
from twobyteasr.timeline.caption_interval_tree import CaptionTree, EditCost, _find
from twobyteasr.timeline.caption_revision import editable
from twobyteasr.timeline.managed_caption_fields import with_rows
from twobyteasr.timeline.native_projection import _caption_view


def document(monkeypatch, *, mode='ties', other=False):
    monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', '1')
    monkeypatch.setenv('TWOBYTE_SUBTITLE_INDEX', '1')
    data = movie(256)
    data.pop('asr_evidence')
    data['studio_state']['caption_timeline'] = {'version': 1, 'instances': {}}
    cues = data['cues']
    cues.reverse()
    for i, row in enumerate(cues):
        row.pop('evidence_refs')
        if other:
            row['speaker_id'] = 'B' if row['speaker_id'] == 'S00' else 'S00'
        # A final nontrivial tie, including the lexicographic ID boundary.
        if i >= 245:
            row.update(start_ms=90000, end_ms=90300 - i % 4)
    if mode == 'unsorted':
        cues[10], cues[50] = cues[50], cues[10]
    if mode == 'sorted':
        cues.sort(key=lambda r: (r['start_ms'], r['end_ms'], r['id']))
    file_order = tuple((r['id'], r['speaker_id']) for r in cues)
    by_time = tuple((r['id'], r['speaker_id']) for r in sorted(
        cues, key=lambda r: (r['start_ms'], r['end_ms'], r['id'])))
    project = SubtitleProject.from_dict(data)
    own_loaded_project(project)
    bind_studio_reader(project)
    return published_root(project), file_order, by_time


@pytest.mark.parametrize('other', [False, True])
def test_ties_preserve_file_order_and_reuse_the_same_pairs_on_first_shift(monkeypatch, other):
    root, file_order, by_time = document(monkeypatch, other=other)
    assert file_order != by_time and root.identities() == file_order
    row = editable(root.tree.get_by_id('c61'))
    row.text = '改字不動時間'
    updated = with_rows(root, [row]).seal()
    shifted, count = _caption_view(updated, {}, (2000, -2000))
    assert count == len(file_order)
    assert shifted.known('_identities') == by_time
    assert shifted.identities() == by_time
    source = root.identities()
    assert all(pair is source[root.tree.original_ranks[pair[0]]] for pair in shifted.identities())
    assert root.identities() == file_order and updated.identities() is source


@pytest.mark.parametrize('mode', ['unsorted', 'sorted', 'off'])
def test_unproven_time_order_and_explicit_fallback(monkeypatch, mode):
    if mode == 'off':
        monkeypatch.setenv('TWOBYTE_QUERY_ORDER', '0')
    root, file_order, by_time = document(monkeypatch, mode=mode)
    assert root.identities() == file_order
    assert '_time_identities' not in vars(root)
    shifted, _ = _caption_view(root, {}, (2000, -2000))
    assert shifted.identities() == by_time


def test_prepared_column_does_not_follow_retiming(monkeypatch):
    root, file_order, by_time = document(monkeypatch)
    assert root.identities() == file_order
    key = by_time[0][0]
    row = editable(root.tree.get_by_id(key))
    row.start_ms, row.end_ms = 120000, 121000
    retimed = with_rows(root, [row]).seal()
    shifted, _ = _caption_view(retimed, {}, (2000, -2000))
    assert shifted.identities() == by_time[1:] + by_time[:1]
    assert root.identities() == file_order


def test_replacement_uses_exact_integer_address_when_possible_and_keeps_half_steps(monkeypatch):
    root, _, _ = document(monkeypatch)
    row = root.tree.get_by_id('c1')
    rows = [replace(row, id=str(i), start_ms=i*100, end_ms=i*100+60) for i in range(300)]
    tree = CaptionTree.capture(rows)
    cost = EditCost()
    changed = tree.replace_row('128', [replace(rows[128], text='new')], cost)
    assert type(changed.place_of('128')[1]) is int
    middle = replace(row, id='other', start_ms=12810, end_ms=12845)
    changed = changed.with_visible_rows((), (middle,))
    assert changed.place_of('other')[1] == Fraction(257, 2)
    assert changed.get_by_id('other') == middle
    gap = changed.with_visible_rows(('128', '129', '130'), ()).open_gap(100, 7, ())
    assert gap.get_by_id('128') is None and gap.get_by_id('129') is None
    assert gap.get_by_id('other') == middle.with_interval(12817, 12852)
    lane = gap.lanes[row.speaker_id]
    for address in (-1, 128, Fraction(513, 4), 129, 130, 300):
        assert _find(lane, address) is None
    assert tree.get_by_id('128') is rows[128] and tree.get_by_id('other') is None


def test_get_by_id_does_not_repeat_fraction_bounds_at_every_level(monkeypatch):
    root, _, _ = document(monkeypatch)
    row = root.tree.get_by_id('c0')
    rows = [replace(row, id=str(i), start_ms=i*100, end_ms=i*100+75) for i in range(4096)]
    tree = CaptionTree.capture(rows)
    extra = replace(row, id='half', start_ms=12810, end_ms=12845)
    changed = tree.with_visible_rows((), [extra])
    calls = []
    original = Fraction._richcmp

    def count(*args):
        calls.append(1)
        return original(*args)

    monkeypatch.setattr(Fraction, '_richcmp', count)
    assert changed.get_by_id('half') == extra
    assert len(calls) <= changed.lanes[row.speaker_id].height + 8
