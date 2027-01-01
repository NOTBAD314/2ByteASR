"""Undo restores a boundary's exact tick. Re-authoring it at the same pixel does not."""
from copy import deepcopy
from types import SimpleNamespace

import pytest

from tests.test_speed_k_axis import evidence, timeline
from twobyteasr.projects.studio_project import load_project, save_project
from twobyteasr.studio import karaoke_editor_ui as ui
from twobyteasr.subtitle_rules import karaoke_timing as kt
from twobyteasr.timeline.clip_speed import clip_timing_command
from twobyteasr.timeline.retime_clock import REMAINDERS
from twobyteasr.timeline.studio_clip_edit import clip_edit_command


def bank(project):
    return project.studio_state['caption_timeline']['instances']['line'].get(REMAINDERS, {})


def compress(timeline):
    project, stack, key = timeline
    project.cues[0].transform[kt.KEY].update(source='manual', marks=[1, 293, 999])
    stack.push(clip_timing_command(project, [('V1', key)], rate=8))
    return SimpleNamespace(project=project, undo_stack=stack), key


def drag(page, index, value):
    timing = kt.timing_of(page.project.cues[0])
    timing['marks'] = kt.drag(timing['marks'], index, value, timing['duration_ms'])
    assert ui.apply_timing(page, 'line', timing)


@pytest.mark.parametrize('timeline, index', [(2407, 0), (2401, 2)], indirect=['timeline'])
@pytest.mark.parametrize('operation', ['return', 'undo', 'rebuild', 'undo_clear'])
def test_explicit_edge_or_original_inset(timeline, index, operation, tmp_path):
    page, key = compress(timeline)
    project, stack = page.project, page.undo_stack
    old = deepcopy(bank(project))
    original = evidence(project)
    expected = [1, 293, 999]
    visible = kt.timing_of(project.cues[0])
    if operation in ('rebuild', 'undo_clear'):
        assert ui.apply_timing(page, 'line', None)
        assert bank(project) == {k: v for k, v in old.items() if not k.startswith('karaoke.')}
        if operation == 'rebuild':
            assert ui.apply_timing(page, 'line', visible)
            expected = [0, 297 if index == 0 else 295, 1000]
        else:
            stack.undo()
            assert bank(project) == old
    else:
        drag(page, index, 12 if index == 0 else 110)
        assert bank(project) == {k: v for k, v in old.items() if k != f'karaoke.{index}'}
        if operation == 'return':
            drag(page, index, visible['marks'][index])
            expected[index] = 0 if index == 0 else 1000
        else:
            stack.undo()
            assert bank(project) == old
    stack.push(clip_edit_command(project, 'V1', 'split', clip_id=key, time_ms=2125))
    saved = load_project(save_project(project, tmp_path/'split.2byteproj'))
    children = [('V1', c.id) for c in saved.video_tracks[0].clips[1:-1]]
    assert len(children) == 2
    stack.push(clip_timing_command(saved, children, rate=1))
    assert kt.timing_of(saved.cues[0])['marks'] == expected
    assert evidence(saved) == original


@pytest.mark.parametrize('timeline', [2407], indirect=True)
@pytest.mark.parametrize('operation, expected', [
    ('untouched', [1, 293, 999]), ('edge', [0, 293, 999]),
    ('middle', [1, 297, 999]), ('realign', [0, 297, 1000]), ('locked', [1, 293, 999]),
])
def test_equal_visible_marks_in_one_dialog(timeline, operation, expected, tmp_path, monkeypatch):
    page, key = compress(timeline)
    project, stack = page.project, page.undo_stack
    old = deepcopy(bank(project))
    visible = kt.timing_of(project.cues[0])
    assert visible['marks'] == [0, 37, 125]
    if operation == 'locked':
        from twobyteasr.design import studio_theme
        # The fixture's page is a namespace, not a QMessageBox parent.
        warnings = []
        monkeypatch.setattr(studio_theme, 'studio_message_box',
                            lambda parent, icon, title, text: warnings.append(text))
        project.studio_state['locked_cue_ids'] = ['line']

    def save(dialog):
        if operation == 'realign':
            dialog._set_timing(deepcopy(visible))
        elif operation != 'untouched':
            index = int(operation == 'middle')
            for tick in (12, visible['marks'][index]):
                dialog.lane.marks[index] = tick
                dialog.lane.changed.emit()
        dialog._save()
        return ui.QDialog.DialogCode.Accepted

    monkeypatch.setattr(ui, 'lyrics_model_ready', lambda: False)
    monkeypatch.setattr(ui.KaraokeEditorDialog, 'exec', save)
    previous = stack.index()
    ui.open_karaoke_editor(page, 'line')
    assert kt.timing_of(project.cues[0]) == visible
    if operation == 'locked':
        assert len(warnings) == 1 and '锁定' in warnings[0]
        assert stack.index() == previous
        del project.studio_state['locked_cue_ids']
    if operation in ('locked', 'untouched'):
        assert bank(project) == old
    else:
        changed = deepcopy(bank(project))
        assert changed != old
        stack.undo()
        assert bank(project) == old
        stack.redo()
        assert bank(project) == changed
    saved = load_project(save_project(project, tmp_path/'equal.2byteproj'))
    stack.push(clip_timing_command(saved, [('V1', key)], rate=1))
    assert kt.timing_of(saved.cues[0])['marks'] == expected


@pytest.mark.parametrize('timeline', [1800], indirect=True)
def test_only_edited_boundary_loses_precision_across_seam(timeline):
    page, key = compress(timeline)
    project = page.project
    assert kt.timing_of(project.cues[0])['marks'] == [1, 212, 300]
    drag(page, 1, 220)
    drag(page, 1, 212)
    page.undo_stack.push(clip_timing_command(project, [('V1', key)], rate=1))
    assert kt.timing_of(project.cues[0])['marks'] == [1, 296, 999]


@pytest.mark.parametrize('timeline', [2407], indirect=True)
def test_clear_does_not_depend_on_parsing_damaged_axis(timeline):
    page, _ = compress(timeline)
    project = page.project
    previous = deepcopy(bank(project))
    project.cues[0].transform[kt.KEY]['spans'] = [[], []]
    assert ui.apply_timing(page, 'line', None)
    assert kt.KEY not in project.cues[0].transform
    assert bank(project) == {k: v for k, v in previous.items() if not k.startswith('karaoke.')}
    page.undo_stack.undo()
    assert bank(project) == previous
    assert project.cues[0].transform[kt.KEY]['spans'] == [[], []]
