"""A project that was read opens for editing, whatever the player does. (QA F01: on a crowded machine it did not.)"""
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication

from tests.test_everyday_actions import film, pump
from twobyteasr.playback.studio_mpv import MpvController, MpvUnavailableError


@contextmanager
def opening(path, monkeypatch, start, seconds=12):
    from twobyteasr.studio import studio_readiness
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    monkeypatch.setattr(studio_readiness, 'STALL_TIMEOUT_S', 3.)
    monkeypatch.setattr(studio_readiness, 'PICTURE_GRACE_S', .5, raising=False)
    monkeypatch.setattr(MpvController, 'start', start)
    monkeypatch.setattr(MpvController, 'close', lambda self: setattr(self, '_process', None))
    monkeypatch.setattr(MpvController, 'recovery_diagnostics', lambda self: {})
    QApplication.instance() or QApplication([])
    page = SubtitleStudioPage()
    try:
        page.resize(1100, 760)
        page.show()
        gate = page._readiness = studio_readiness.StudioReadiness(page)
        gate.begin(path)
        pump(seconds, lambda: gate.ready or gate.profile.get('error'))
        assert gate.ready and not gate.profile.get('error'), gate.profile.get('error')
        yield page, gate
    finally:
        page.close_page()
        page.close()
        page.deleteLater()
        QApplication.processEvents()


def edit_and_save(page):
    assert page.cue_controller.set_text('one', 'changed')
    page.undo_stack.undo()
    page.undo_stack.redo()
    done = []
    page.save(on_finished=lambda path, error: done.append(error))
    pump(20, lambda: done)
    assert done == [None] and page.project.cues[0].text == 'changed'


def silent(player, *_args, **_kwargs):
    player._process = SimpleNamespace(poll=lambda: 0, pid=0)


def test_a_player_that_cannot_start_leaves_the_project_and_says_why(tmp_path, monkeypatch):
    def start(player, *_args, **_kwargs):
        raise MpvUnavailableError('the player is not there')
    with opening(film(tmp_path), monkeypatch, start) as (page, gate):
        label = page.video._graphics_failure_label
        assert label.isVisible() and label.text() == 'the player is not there'
        page.toggle_playback() if hasattr(page, 'toggle_playback') else None
        edit_and_save(page)


def test_a_player_that_was_given_up_leaves_the_project(tmp_path, monkeypatch):
    from twobyteasr.studio.studio_video_canvas import MpvCanvas
    monkeypatch.setattr(MpvCanvas, 'load', lambda self, *_args, **_kwargs: self._fail_player_recovery('gave up'))
    with opening(film(tmp_path), monkeypatch, silent) as (page, gate):
        assert page.video._graphics_failure_label.text() == 'gave up'
        edit_and_save(page)


def test_a_slow_player_brings_its_picture_and_the_captions_later(tmp_path, monkeypatch):
    from twobyteasr.studio import studio_readiness
    from twobyteasr.studio.studio_video_canvas import MpvCanvas
    there, presented = [], []
    monkeypatch.setattr(MpvCanvas, 'load', lambda self, *_args, **_kwargs: None)
    monkeypatch.setattr(studio_readiness, 'player_surface_ready', lambda page: bool(there))
    with opening(film(tmp_path), monkeypatch, silent) as (page, gate):
        assert page.video._graphics_failure_label.isVisible()
        edit_and_save(page)
        monkeypatch.setattr(page, '_present_caption_scene', lambda: presented.append(True))
        pump(.6)
        assert not presented
        there.append(True)
        page.video._graphics_picture_ready()
        pump(.6)
        assert presented == [True] and page.video._graphics_failure_label.isHidden()


def test_a_film_exchanged_under_the_same_name_does_not_lock_the_project(tmp_path, monkeypatch):
    # Relinking is done in the workbench, so a project that does not open could not be helped at all.
    import json
    from tests.studio_layers import opened
    path = film(tmp_path, probed=False)
    data = json.loads(path.read_text('utf-8'))
    data['media']['fingerprint'] = data['media_pool'][0]['fingerprint'] = 'the film that was there before'
    path.write_text(json.dumps(data, ensure_ascii=False), 'utf-8', newline='\n')
    for text in ('changed', 'changed again'):
        with opened(path, monkeypatch) as page:
            pump(1.)
            assert not page.undo_stack.count()          # a look at the film is no step of the user's
            assert page.cue_controller.set_text('one', text)
            done = []
            page.save(on_finished=lambda saved, error: done.append(error))
            pump(20, lambda: done)
            assert done == [None]
    with opened(path, monkeypatch) as page:
        assert page.project.cues[0].text == 'changed again' and page.project.media.duration_ms > 1000
