"""嵌套 / 预合成 in the Studio: the timeline menu, the nest's own window, and the way back."""
import json
import threading
from pathlib import Path

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication, QMenu

from twobyteasr.caption_style import caption_parents
from twobyteasr.timeline import nested_sequences as nests

from .studio_layers import opened, studio
from .test_nested_sequences import add_matte, clips, painted, previewed
from .test_w2e_object_mask_and_tracking import await_gui


@pytest.fixture
def boxes(tmp_path, monkeypatch):
    with studio(tmp_path, monkeypatch) as page:
        red = add_matte(page, '#e03030', position_x=.3, position_y=.4, scale_x=.4, scale_y=.4)
        green = add_matte(page, '#30c050', position_x=.55, position_y=.55, scale_x=.3, scale_y=.3, opacity=.7)
        page.undo_stack.clear()
        yield page, red, green


def select(page, video, cues=()):
    from twobyteasr.timeline.studio_selection import ClipSelection
    page.timeline._publish_clip_selection(ClipSelection(set(video), set(), set(cues)))
    QApplication.processEvents()


def menu_for(page, clip_id, monkeypatch):
    """The timeline's own right-click menu on ``clip_id`` (shown, not run: its actions are returned)."""
    from PySide6.QtCore import QPoint
    from twobyteasr.studio import studio_video_flow
    shown = []

    class Shown(QMenu):
        def exec(self, *_args):
            shown.append(self)
    monkeypatch.setattr(studio_video_flow, 'create_studio_menu', lambda parent=None, **_options: Shown(parent))
    page._show_video_track_menu(clips(page)[clip_id][0], clip_id, QPoint(0, 0))
    return shown[0], {action.text(): action for action in shown[0].actions()}


def test_the_menu_nests_the_selection_and_its_captions(boxes, monkeypatch):
    page, red, green = boxes
    film = page.project.video_tracks[0].clips[0].id
    select(page, [film, red])
    _menu, actions = menu_for(page, red, monkeypatch)
    refused = next(action for text, action in actions.items() if text.startswith('嵌套 / 预合成'))
    assert not refused.isEnabled() and '主录像' in refused.text()
    select(page, [red, green], ['cue'])
    page.timeline.selected_video_clip_id = green          # right-clicking the other one must keep both
    _menu, actions = menu_for(page, red, monkeypatch)
    actions['嵌套 / 预合成'].trigger()
    QApplication.processEvents()
    assert page.undo_stack.count() == 1 and page.undo_stack.undoText() == '嵌套序列'
    host = next(clip for _track, clip in clips(page).values() if nests.nest_id(clip.effects))
    assert red not in clips(page) and caption_parents.ref_of(page.project, 'cue')['clip_id'] == host.id
    assert page.timeline.selected_video_clip_id == host.id and page.timeline.selected_segment_ids == {host.id}
    _menu, actions = menu_for(page, host.id, monkeypatch)
    assert '打开嵌套序列' in actions
    page.undo_stack.undo()
    assert red in clips(page) and caption_parents.ref_of(page.project, 'cue') is None


def test_a_nest_opens_in_its_own_window_and_its_edits_come_back(boxes, tmp_path):
    from twobyteasr.studio.nested_sequence_ui import nest_selection
    page, red, green = boxes
    info = nest_selection(page, {red, green})
    before, steps = painted(page.project, 400), page.undo_stack.count()
    page.timeline.nested_sequence_requested.emit(info['track_id'], info['clip_id'])      # what a double-click sends
    window = page._nested_editors[info['sequence_id']]
    await_gui(lambda: window.ready, lambda: window.page._project_view_state, seconds=10)
    inner = window.page
    assert [[clip.id for clip in track.clips] for track in inner.project.video_tracks] == [[red], [green]]
    assert window.windowTitle().endswith(nests.record_of(page.project, info['sequence_id'])['name'])
    track = next(track.id for track in inner.project.video_tracks if any(clip.id == red for clip in track.clips))
    inner._video_transform_committed(track, red, dict(position_x=.75))                # an edit inside the nest
    assert inner.undo_stack.count() == 1 and page.undo_stack.count() == steps          # the main project waits
    window.done.click()
    QApplication.processEvents()
    assert page.undo_stack.count() == steps + 1 and page.undo_stack.undoText() == '编辑嵌套序列'
    record = nests.record_of(page.project, info['sequence_id'])
    assert next(clip for row in record['video_tracks'] for clip in row['clips'] if clip['id'] == red)['transform']['position_x'] == .75
    await_gui(lambda: Path(record['render']['path']).is_file(), 'waiting for edited nest picture', seconds=10)
    after = painted(page.project, 400)
    assert abs(int(after[108, 120][0]) - int(before[108, 120][0])) > 40                # the red block left its place
    assert info['sequence_id'] not in page.__dict__.get('_nested_editors', {}) or not window.isVisible()
    from twobyteasr.projects.studio_project import studio_settings_path
    settings = studio_settings_path()
    recent = json.loads(settings.read_text('utf-8')).get('recent_projects', []) if settings.is_file() else []
    assert not any('nested-edit' in str(item) for item in recent)                      # the working copy is not listed


def test_closing_without_edits_changes_nothing(boxes):
    from twobyteasr.studio.nested_sequence_ui import nest_selection, open_nested_sequence
    page, red, green = boxes
    info = nest_selection(page, {red, green})
    steps = page.undo_stack.count()
    window = open_nested_sequence(page, info['track_id'], info['clip_id'])
    assert open_nested_sequence(page, info['track_id'], info['clip_id']) is window     # one window per nest
    await_gui(lambda: window.ready, lambda: window.page._project_view_state, seconds=10)
    window.close()
    QApplication.processEvents()
    assert page.undo_stack.count() == steps


def nest_asset(project, sequence_id):
    return next(asset for asset in project.media_pool if asset.video_metadata.get('nestedSequence') == sequence_id)


def test_a_deleted_nest_picture_is_drawn_again_when_the_project_opens(boxes, tmp_path, monkeypatch):
    """The picture file is gone: opening the project draws it again, off the GUI thread, with progress."""
    from twobyteasr.exports import nested_render
    from twobyteasr.projects.studio_project_controller import save_project
    from twobyteasr.studio.nested_sequence_ui import nest_selection
    page, red, green = boxes
    info = nest_selection(page, {red, green})
    before = painted(page.project, 400), previewed(page.project, 400)
    picture = Path(nests.record_of(page.project, info['sequence_id'])['render']['path'])
    saved = save_project(page.project, tmp_path/'nested.2byteproj')
    picture.unlink()
    threads, gate, draw = [], threading.Event(), nested_render.render_graph

    def drawn(graph, **options):
        threads.append(threading.current_thread() is threading.main_thread())
        gate.wait(10)                                   # held, so the progress can be seen
        return draw(graph, **options)
    monkeypatch.setattr(nested_render, 'render_graph', drawn)
    with opened(saved, monkeypatch) as again:
        asset, health = nest_asset(again.project, info['sequence_id']), again.media_availability
        await_gui(lambda: threads, 'the missing picture was not drawn again', seconds=10)
        assert threads == [False]                       # not on the GUI thread
        await_gui(lambda: health.banner.isVisible() and '重画嵌套画面' in health.label.text(), lambda: health.label.text())
        gate.set()
        await_gui(lambda: picture.is_file() and not asset.offline, lambda: (picture.is_file(), asset.offline,
                                                                            health.label.text()), seconds=20)
        assert asset.canonical_source == str(picture)   # the same digest, the same file: the project is unchanged
        assert np.abs(painted(again.project, 400) - before[0]).mean() < .6
        assert np.abs(previewed(again.project, 400) - before[1]).mean() < .8
        await_gui(lambda: not health.banner.isVisible(), lambda: health.label.text())
        assert threads == [False]                       # drawn once


def test_a_nest_from_another_computer_uses_this_computers_folder(boxes, tmp_path, monkeypatch):
    from twobyteasr.exports import nested_render
    from twobyteasr.projects.studio_project_controller import save_project
    from twobyteasr.studio.nested_sequence_ui import nest_selection
    page, red, green = boxes
    info = nest_selection(page, {red, green})
    record = nests.record_of(page.project, info['sequence_id'])
    here = record['render']['path']
    elsewhere = str(tmp_path/'another-computer'/'nested-renders'/Path(here).name)
    nest_asset(page.project, info['sequence_id']).canonical_source = record['render']['path'] = elsewhere
    saved = save_project(page.project, tmp_path/'moved.2byteproj')
    with opened(saved, monkeypatch) as again:
        asset = nest_asset(again.project, info['sequence_id'])
        await_gui(lambda: asset.canonical_source == here and not asset.offline,
                  lambda: (asset.canonical_source, asset.offline), seconds=20)
        assert nests.record_of(again.project, info['sequence_id'])['render']['path'] == here
        assert Path(here).parent == nested_render.renders_root()


def test_the_automatic_cleanup_follows_the_storage_settings(boxes, monkeypatch):
    from twobyteasr.exports import nested_render
    from twobyteasr.storage.storage_service import StorageService
    from twobyteasr.studio import nested_sequence_ui
    page, _red, _green = boxes
    calls = []
    monkeypatch.setattr(nested_render, 'prune', lambda keep, **options: calls.append((set(keep), options)) or {})
    service = StorageService()
    service.save_policy(dict(service.policy(), enabled=False))
    assert nested_sequence_ui.schedule_cleanup(page, force=True) is None and calls == []
    service.save_policy(dict(service.policy(), enabled=True, retention_days=11))
    nested_sequence_ui.schedule_cleanup(page, force=True).join(10)
    assert calls and calls[0][1] == {'days': 11}
    calls.clear()
    assert nested_sequence_ui.schedule_cleanup(page) is None and calls == []      # not again so soon
