"""A project with clip candidates can be saved, whoever found them and whatever version wrote them (QA F90, 2026-12-26)."""
import pytest

from tests import translation_layers as walk
from twobyteasr.timeline.studio_edit_commands import replace_candidates_command
from twobyteasr.timeline.studio_edit_sequence import HighlightCandidate, sequence_of


def saved(page):
    page.save()
    walk.pump(8, lambda: any(word in page.save_state.text() for word in ('已保存', '失败')))
    return page.save_state.text(), page.save_state.toolTip()


def by_hand(page):
    page.timeline.playhead_ms = 2000
    page._mark_in()
    page.timeline.playhead_ms = 5000
    page._mark_out()
    page._add_io_candidate()


def by_ai(page, **more):
    found = HighlightCandidate(id='c1', title='x', source_in_ms=2000, source_out_ms=5000, score=.8, **more)
    page.undo_stack.push(replace_candidates_command(page.project, [found], '更新剪辑候选', page._sequence_changed))


def unconfirmed(page):
    by_ai(page, range_status='unconfirmed')


@pytest.mark.parametrize('found', [by_hand, by_ai, unconfirmed])
def test_save_undo_redo_and_open_again(tmp_path, monkeypatch, found):
    path = walk.film(tmp_path)
    with walk.opened(path, monkeypatch) as page:
        walk.pump(.5)
        found(page)
        assert saved(page) == ('已保存', '')
        page.undo_stack.undo()
        assert saved(page) == ('已保存', '')
        page.undo_stack.redo()
        assert saved(page) == ('已保存', '')
        kept = [c.to_dict() for c in sequence_of(page.project).clip_candidates]
        assert len(kept) == 1
    with walk.opened(path, monkeypatch) as page:
        walk.pump(.5)
        assert [c.to_dict() for c in sequence_of(page.project).clip_candidates] == kept
        page.timeline.playhead_ms = 3000
        page._add_timeline_marker()
        assert saved(page) == ('已保存', '')


def test_a_candidate_changed_behind_the_command_still_stops_the_save(tmp_path, monkeypatch):
    with walk.opened(walk.film(tmp_path), monkeypatch) as page:
        walk.pump(.5)
        by_ai(page)
        assert saved(page) == ('已保存', '')
        candidate = sequence_of(page.project).clip_candidates[0]
        path = page.session.project_path
        previous = path.read_bytes()
        candidate.source_out_ms += 1000
        # Observe the refusal directly. An unattended interactive save would
        # block in the modal "save a copy" dialog before this test can finish.
        completed = []
        try:
            page.save(on_finished=lambda target, error: completed.append((target, error)))
            walk.pump(8, lambda: bool(completed))
            said = page.save_state.text()
        finally:
            candidate.source_out_ms -= 1000
        assert '失败' in said
        assert len(completed) == 1 and completed[0][1] is not None
        assert path.read_bytes() == previous


def test_comparison_keeps_present_fields_even_when_invalid():
    from twobyteasr.projects.unified_background import _saved_candidates
    row = HighlightCandidate(id='c1', title='x', source_in_ms=2000, source_out_ms=5000).to_dict()
    row.update(user_confirmed=1, future_key='opaque', recommended_range={'start_ms': 1, 'end_ms': 2})
    result = _saved_candidates({'clip_candidates': [row]})['clip_candidates'][0]
    assert type(result['user_confirmed']) is int
    assert result == row
