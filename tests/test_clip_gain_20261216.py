"""G changes the chosen clip's volume, not the track's (2026-12-16, user: 「按 G 我希望能单独调整选中的 dB，而不是
整条音轨一起改」): what is chosen, what is heard, drawn, saved and undone, and when the track mixer still opens."""
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QUndoStack
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from twobyteasr.playback.audio_graph import capture_audio_graph
from twobyteasr.playback.playback_plan import playback_plan
from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject
from twobyteasr.projects.studio_project_controller import load_project, save_project
from twobyteasr.studio import clip_gain_popup, timeline_track_gain
from twobyteasr.studio.clip_gain_popup import ClipGainPopup, chosen, open_clip_gain
from twobyteasr.studio.shortcut_registry import BY_ID
from twobyteasr.timeline.clip_gain import chosen_sounds, clip_gains_command
from twobyteasr.timeline.source_selection import SourceInsertCommand, SourceSelection
from twobyteasr.timeline.studio_clip_edit import push_playhead_edit
from twobyteasr.timeline.studio_media_pool import add_media_asset
from twobyteasr.timeline.studio_track_gain import track_gain_db

APP = QApplication.instance() or QApplication([])


@pytest.fixture
def project(tmp_path):
    """V2 with one linked clip cut into 0–2 and 2–6 seconds, and music on a lane of its own."""
    project = SubtitleProject(StudioMedia('film.mp4', duration_ms=10_000, width=64, height=48))
    project.validate()
    for name in ('game.mp4', 'music.wav'):
        (tmp_path/name).write_bytes(b'not decoded here')
    film = add_media_asset(project, tmp_path/'game.mp4', duration_ms=6000, audio_metadata={'has_audio': True},
                           video_metadata={'has_video': True, 'width': 64, 'height': 48})
    music = add_media_asset(project, tmp_path/'music.wav', duration_ms=6000, audio_metadata={'has_audio': True})
    film.offline = music.offline = False
    stack = QUndoStack()
    stack.push(SourceInsertCommand(project, SourceSelection(film.asset_id, 0, 6000, 'av'), 0))
    push_playhead_edit(stack, project, 'split', 2000)
    stack.clear()
    return project


def clips(project, name):
    asset = next(a.asset_id for a in project.media_pool if a.canonical_source.endswith(name))
    return (sorted((c for t in project.video_tracks for c in t.clips if c.asset_id == asset), key=lambda c: c.timeline_in_ms),
            sorted(((t.id, c) for t in project.audio_tracks for c in t.clips if c.asset_id == asset),
                   key=lambda row: row[1].timeline_in_ms))


def levels(project):
    return {row['audio_clip_id']: row['gain_db'] for row in capture_audio_graph(project)['segments']}


def test_one_clip_of_a_cut_is_changed_and_nothing_else(project, tmp_path):
    (first, second), ((lane, left), (_, right)) = clips(project, 'game.mp4')
    _, ((music_lane, music),) = clips(project, 'music.wav')
    sounds = chosen_sounds(project, [second.id])
    assert [(s.track_id, s.clip_id) for s in sounds] == [(lane, right.id)]
    stack = QUndoStack()
    stack.push(clip_gains_command(project, {(lane, right.id): -9.5}))
    heard = levels(project)
    assert heard[right.id] == -9.5 and heard[left.id] == 0 and heard[music.id] == 0
    assert track_gain_db(project, lane) == 0
    save_project(project, tmp_path/'p.2byteproj')
    assert levels(load_project(tmp_path/'p.2byteproj'))[right.id] == -9.5
    stack.undo()
    assert levels(project)[right.id] == 0
    stack.redo()
    assert levels(project)[right.id] == -9.5


def test_a_row_that_was_clicked_keeps_to_its_own_sound(project):
    (first, _), ((lane, left), _) = clips(project, 'game.mp4')
    _, ((music_lane, music),) = clips(project, 'music.wav')
    both = chosen_sounds(project, [first.id], [music.id])
    assert {s.clip_id for s in both} == {left.id, music.id}
    assert [s.clip_id for s in chosen_sounds(project, [first.id], [music.id], music_lane)] == [music.id]
    assert {s.clip_id for s in chosen_sounds(project, [first.id], [music.id], 'A9')} == {left.id, music.id}
    assert chosen_sounds(project) == []


def test_a_locked_track_refuses(project):
    _, ((lane, left), _) = clips(project, 'game.mp4')
    next(t for t in project.audio_tracks if t.id == lane).locked = True
    with pytest.raises(ValueError, match='锁定'):
        clip_gains_command(project, {(lane, left.id): -3})


PAGES = []       # a workbench outlives its popups; the garbage collector must not take one apart between two tests


class Page(QWidget):
    """The parts of the workbench the popup uses."""
    def __init__(self, project, videos=(), audio=(), lane=''):
        super().__init__()
        self.project, self.undo_stack, self.hints, self.mixer = project, QUndoStack(), [], []
        self.timeline = QWidget(self)
        self.timeline.clip_selection = lambda: SimpleNamespace(video_ids=set(videos), audio_ids=set(audio), cue_ids=set())
        self.timeline.selected_video_clip_id, self.timeline.selected_audio_track_id = '', lane
        self.timeline._media_clip_rect = lambda *_: QRect(10, 10, 80, 20).toRectF()
        self.refreshed = 0
        PAGES.append(self)

    def _refresh_audio_mix_only(self): self.refreshed += 1
    def _show_studio_hint(self, text): self.hints.append(text)
    def _show_track_gain(self, lane=''): self.mixer.append(lane)


def opened(page):
    assert open_clip_gain(page)
    APP.processEvents()
    return page._clip_gain_popup


def test_the_popup_is_heard_while_it_moves_and_is_one_step(project):
    (_, second), ((lane, left), (_, right)) = clips(project, 'game.mp4')
    page = Page(project, [second.id])
    popup = opened(page)
    popup.fader.setValue(-6.)
    assert popup.spin.value() == -6. and page._clip_gain_preview == {right.id: -6.} == page.timeline._clip_gain_previews
    assert right.gain_db == 0 and page.refreshed
    popup.spin.setValue(-12.)
    QTest.keyClick(popup.spin, Qt.Key.Key_Return)
    assert page.undo_stack.count() == 1 and right.gain_db == -12. and left.gain_db == 0
    assert page._clip_gain_preview == {} and page._clip_gain_popup is None
    page.undo_stack.undo()
    assert right.gain_db == 0


@pytest.mark.parametrize('end, kept', [('escape', False), ('outside', True), ('g', True)])
def test_how_it_closes(project, end, kept):
    (_, second), (_, (_, right)) = clips(project, 'game.mp4')
    page = Page(project, [second.id])
    popup = opened(page)
    popup.fader.setValue(4.)
    if end == 'outside':
        popup.close()
    else:
        QTest.keyClick(popup.fader, Qt.Key.Key_Escape if end == 'escape' else Qt.Key.Key_G)
    assert right.gain_db == (4. if kept else 0.) and page.undo_stack.count() == int(kept)
    assert page._clip_gain_preview == {}


def test_an_unchanged_value_leaves_no_step(project):
    (first, _), _ = clips(project, 'game.mp4')
    page = Page(project, [first.id])
    opened(page).close()
    assert page.undo_stack.count() == 0


def test_clips_with_different_volumes_move_together(project):
    (first, second), ((lane, left), (_, right)) = clips(project, 'game.mp4')
    left.gain_db, right.gain_db = -3., 20.
    page = Page(project, [first.id, second.id])
    popup = opened(page)
    assert popup.together and popup.spin.value() == 0.
    popup.spin.setValue(6.)
    popup.close()
    assert (left.gain_db, right.gain_db) == (3., 24.) and page.undo_stack.count() == 1


def test_without_a_clip_the_mixer_still_opens(project):
    from twobyteasr.studio.studio_video_flow import StudioVideoFlowMixin as Flow
    page = Page(project)
    Flow._show_gain(page)
    assert page.mixer == ['']
    assert BY_ID['track_gain'].default == 'G' and BY_ID['track_mixer'].default == 'Shift+G'


def test_the_sound_at_the_playhead_takes_the_preview(project):
    """What the workbench sends to the audio engine while the fader moves."""
    from twobyteasr.studio.studio_video_flow import StudioVideoFlowMixin as Flow
    (_, second), (_, (_, right)) = clips(project, 'game.mp4')
    page = SimpleNamespace(project=project, _clip_gain_preview={right.id: -7.}, _past_verified_source_end=lambda *_: False)
    rows = {row['audio_clip_id']: row['gain_db'] for row in Flow._multitrack_audio_layers(page, 3000)}
    assert rows[right.id] == -7. and [v for k, v in rows.items() if k != right.id] == [0.]
