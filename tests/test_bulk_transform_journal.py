"""2026-12-04: a bulk caption transform tells the edit journal what it changed.

The undo stack used to deep-copy the whole project before and after every
command and compare the two. ``BulkTransformCommand.journal_delta`` gives the
same records directly; these tests hold the two together, check that history
checkout still restores every caption, and that the journal stays out of render
revisions (it grows with every undo step and no caption reads it).
"""
import pytest
from PySide6.QtWidgets import QApplication, QWidget

from .test_caption_transform_benchmark import bulk_project

COUNT = 40


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


def _stack(project):
    from twobyteasr.studio.history_drawer_ui import HistoryStack
    page = QWidget()
    page.project = project
    return page, HistoryStack(page)


def _command(project, language, changes, **options):
    from twobyteasr.caption_style.bulk_transform_preparation import BulkTransformCommand
    from twobyteasr.caption_style.scoped_transform import transform_plan
    from twobyteasr.projects.studio_revisions import freeze_json
    ids = [cue.id for cue in project.cues]
    planned = transform_plan(project, ids, language, changes, **options)
    entries = {cue.id: (freeze_json(cue.transform), freeze_json(planned[cue.id]))
               for cue in project.cues if cue.id in planned and planned[cue.id] != cue.transform}
    assert entries
    return BulkTransformCommand(project, entries, None)


CASES = [
    ('mono position', False, 'original', {'position_x': 900.}, {}),
    ('mono both axes', False, 'original', {'position_x': 800., 'position_y': 860.}, {}),
    ('mono scale', False, 'original', {'scale_x': 118.}, {}),
    ('translation line', True, 'translation', {'position_y': 300.}, {}),
    ('bilingual original scale', True, 'original', {'scale_x': 90., 'scale_y': 90.}, {}),
]


@pytest.mark.parametrize('name, bilingual, language, changes, options', CASES, ids=[case[0] for case in CASES])
def test_the_command_reports_exactly_what_a_whole_project_comparison_finds(
        app, tmp_path, monkeypatch, name, bilingual, language, changes, options):
    from twobyteasr.studio import history_drawer_ui as history
    project = bulk_project(tmp_path, bilingual, COUNT)
    project.validate()
    page, stack = _stack(project)
    # Twice: the first edit creates each caption's transform, the second changes values in it.
    for round_, scale in enumerate((1., 1.07)):
        command = _command(project, language, {key: value * scale for key, value in changes.items()}, **options)
        before = history._capture(project)
        captures = []
        original = history._capture
        monkeypatch.setattr(history, '_capture', lambda target: (captures.append(1), original(target))[1])
        stack.push(command)
        monkeypatch.setattr(history, '_capture', original)
        assert not captures, 'the fast path must not copy the whole project'
        graph = history.journal(project)
        node = graph['nodes'][graph['head']]
        expected = history._diff(before, history._capture(project))
        assert node['delta'] == expected, (name, round_)
        assert len(node['delta']) >= 2 * COUNT and node['label'] == '调整字幕变换'


def test_a_studio_state_key_added_by_the_commit_is_in_the_record_too(app, tmp_path):
    """Old review confirmations are preserved on the first edit: one more key, one more record."""
    from twobyteasr.studio import history_drawer_ui as history
    from twobyteasr.subtitle_rules.current_issues import LEGACY_INPUTS
    project = bulk_project(tmp_path, False, COUNT)
    project.studio_state.update(manual_caption_text={'c1': 'typed by hand'}, review_confirmations={'c1': 'kept'})
    project.validate()
    page, stack = _stack(project)
    command = _command(project, 'original', {'position_x': 640.})
    before = history._capture(project)
    stack.push(command)
    graph = history.journal(project)
    delta = graph['nodes'][graph['head']]['delta']
    assert LEGACY_INPUTS in project.studio_state and delta[-1][0] == ['studio_state', LEGACY_INPUTS]
    assert delta == history._diff(before, history._capture(project))


def test_history_checkout_restores_every_caption_through_the_reported_records(app, tmp_path):
    from twobyteasr.studio import history_drawer_ui as history
    project = bulk_project(tmp_path, True, COUNT)
    project.validate()
    page, stack = _stack(project)
    start = [dict(cue.transform or {}) for cue in project.cues]
    stack.push(_command(project, 'original', {'position_x': 700., 'position_y': 820.}))
    first = history.journal(project)['head']
    moved = [dict(cue.transform) for cue in project.cues]
    stack.push(_command(project, 'translation', {'scale_x': 130.}))
    second = history.journal(project)['head']
    scaled = [dict(cue.transform) for cue in project.cues]
    assert moved != start and scaled != moved
    assert stack.checkout(first) and [dict(cue.transform) for cue in project.cues] == moved
    assert stack.checkout(history.ROOT) and [dict(cue.transform or {}) for cue in project.cues] == start
    assert stack.checkout(second) and [dict(cue.transform) for cue in project.cues] == scaled
    stack.undo()                                    # the checkout itself is one undo step
    assert [dict(cue.transform or {}) for cue in project.cues] == start


def test_the_edit_journal_is_saved_but_is_not_render_state(app, tmp_path):
    from twobyteasr.projects.studio_project import load_project, save_project
    from twobyteasr.projects.studio_revisions import EDIT_JOURNAL_KEY, FrozenMap, StudioRevisionStore, freeze_json
    from twobyteasr.studio import history_drawer_ui as history
    assert history.KEY == EDIT_JOURNAL_KEY
    project = bulk_project(tmp_path, False, COUNT)
    project.validate()
    page, stack = _stack(project)
    store = StudioRevisionStore(project)
    render = store.render.studio_state
    assert isinstance(render, FrozenMap)
    stack.push(_command(project, 'original', {'position_x': 700.}))
    assert history.journal(project)['nodes']
    # In the project and in a save ...
    assert EDIT_JOURNAL_KEY in dict(store._frozen_studio_state().items)
    assert store._frozen_studio_state() == freeze_json(project.studio_state)
    assert EDIT_JOURNAL_KEY in dict(store._capture_persistence(1, deep=True).studio_state.items)
    assert EDIT_JOURNAL_KEY in dict(store._capture_persistence(2).studio_state.items)
    reopened = load_project(save_project(project, tmp_path / 'journal.2byteproj'))
    assert history.journal(reopened)['nodes'].keys() == history.journal(project)['nodes'].keys()
    # ... but not in what the caption threads and the ASS process are handed, and a new
    # node alone leaves that state the very same object (nothing to rebuild).
    without = store._frozen_studio_state(history=False)
    assert EDIT_JOURNAL_KEY not in dict(without.items)
    assert without == freeze_json({key: value for key, value in project.studio_state.items() if key != EDIT_JOURNAL_KEY})
    stack.push(_command(project, 'original', {'position_x': 720.}))
    assert store._frozen_studio_state(history=False) is without
    assert EDIT_JOURNAL_KEY not in dict(store._capture_render(3).studio_state.items)
