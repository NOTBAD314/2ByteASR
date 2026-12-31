"""Exercise the real canvas and mpv binding queue without opening a window."""
from types import SimpleNamespace as NS

import pytest

from twobyteasr.playback.studio_mpv import MpvController
from twobyteasr.studio.canvas_media_binding import CanvasMediaBindingMixin
from twobyteasr.studio.canvas_overlays import CanvasOverlaysMixin


class Canvas(CanvasMediaBindingMixin, CanvasOverlaysMixin):
    ADVANCED_OVERLAY_ID = 1

    def _studio_page(self):
        return self.page


@pytest.fixture
def bound(tmp_path):
    exe = tmp_path / 'mpv.exe'
    exe.touch()
    video = Canvas()
    player = video.controller = MpvController(exe)
    player._process = NS(poll=lambda: None)
    player._subtitle_media_ready = True
    player.sent = []
    player._send = lambda cmd: player.sent.append(cmd) or {}
    player.get_property = lambda key, default=None: {'track-list': [], 'sid': 4}.get(key, default)
    player.queue = []
    player._post = lambda work, **kw: player.queue.append((work, kw)) or True
    project = NS(render_settings={'_cue_domain': 'timeline'})
    video.page = NS(project=project, _caption_scene=NS(project=project, active=True, closed=False))
    video._active_compositor_overlays = set()
    video._native_subtitle_visible = True
    video._native_subtitle_visibility_controller = None
    video.set_native_subtitle_visible(False)
    flush(player)
    player.sent.clear()
    for number in (1, 2):
        (tmp_path / f'{number}.ass').write_text('[Events]\nDialogue: 0,00:00:00.00,00:00:01.00,Default,,0,0,0,,字',
                                                encoding='utf8')
    return video


def flush(player):
    while player.queue:
        work, _ = player.queue.pop(0)
        work()


def test_scene_retains_latest_ass_and_restores_before_native_visibility(bound, tmp_path):
    player = bound.controller
    bound.reload_subtitle(str(tmp_path / '1.ass'))
    latest = str(tmp_path / '2.ass')
    bound.reload_subtitle(latest)
    bound.set_native_subtitle_visible(True)  # scene still owns every frame
    assert not player.queue and not player.sent
    bound.page._caption_scene.active = False
    bound.set_native_subtitle_visible(True)
    assert [opts['foreground'] for _, opts in player.queue] == [True, True]
    flush(player)
    assert player.sent == [['set_property', 'sub-visibility', False], ['sub-add', latest, 'select'],
                           ['set_property', 'sub-visibility', True]]
    assert player._studio_subtitle_sid == 4
    bound.set_native_subtitle_visible(True)
    assert not player.queue


@pytest.mark.parametrize('changed', ['project', 'media'])
def test_deferred_track_never_crosses_a_binding(bound, tmp_path, changed):
    player = bound.controller
    bound.reload_subtitle(str(tmp_path / '1.ass'))
    assert not player.queue
    bound.page._caption_scene.active = False
    if changed == 'project':
        bound.page.project = NS(render_settings={})
    else:
        player._begin_subtitle_media('new.mp4')
    bound.set_native_subtitle_visible(True)
    flush(player)
    assert not any(command[0] == 'sub-add' for command in player.sent)
    assert not player._desired_subtitle_path


@pytest.mark.parametrize('mode', ['source_cues', 'inactive', 'closed', 'before_visibility', 'unconfirmed_hide'])
def test_ordinary_native_and_explicit_visibility_loads_are_eager(bound, tmp_path, mode):
    player = bound.controller
    if mode == 'source_cues':
        bound.page.project.render_settings.clear()
    if mode == 'inactive':
        bound.page._caption_scene.active = False
    if mode == 'closed':
        bound.page._caption_scene.closed = True
    if mode == 'unconfirmed_hide':
        player._record_visual_applied('subtitle', True)
    path = str(tmp_path / '2.ass')
    bound.reload_subtitle(path, before_visibility=mode == 'before_visibility')
    flush(player)
    assert ['sub-add', path, 'select'] in player.sent


def test_missing_handoff_cannot_reveal_a_previous_file(bound, tmp_path):
    path = tmp_path / '1.ass'
    bound.reload_subtitle(str(path))
    path.unlink()
    bound.page._caption_scene.active = False
    bound.set_native_subtitle_visible(True)
    assert not bound.controller.queue
    assert bound._native_subtitle_visibility_controller is None
