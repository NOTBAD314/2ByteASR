"""An edit may reuse the media map, never an old play intent or a stale EDL."""
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.playback.playback_plan import playback_plan
from twobyteasr.projects.save_ownership import bind_studio_reader
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, load_project, save_project
from twobyteasr.projects.studio_runtime_state import DirtyDomain, state_for
from twobyteasr.studio import studio_cut_preview
from twobyteasr.timeline.studio_commands import SetCueFieldsCommand


def test_text_reuses_media_map_but_retires_pending_lyrics(tmp_path):
    app = QApplication.instance() or QApplication([])
    p = SubtitleProject(StudioMedia('sample.mp4', duration_ms=80000),
                        cues=[StudioCue(str(i), i*1000, i*1000+750, '原文') for i in range(75)])
    p.render_settings['_cue_domain'] = 'timeline'
    p = load_project(save_project(p, tmp_path / 'edit.2byteproj'), defer_caption_index=True)
    bind_studio_reader(p)
    runtime = state_for(p)
    plan = playback_plan(p)
    command = SetCueFieldsCommand(p, '3', {'text': '新字'}, '编辑')
    for action in (command.redo, command.undo, command.redo):
        revision = runtime.playback_revision
        action()
        assert runtime.playback_revision > revision
        assert playback_plan(p) is plan
    revision = runtime.playback_revision
    with runtime.transaction(p, action_id='select', dirty=DirtyDomain.CUE_SELECTION | DirtyDomain.TRANSFORM,
                             selection_after='4'):
        pass
    assert runtime.playback_revision == revision and playback_plan(p) is plan
    with runtime.transaction(p, action_id='audio', dirty=DirtyDomain.AUDIO_GAIN):
        pass
    assert playback_plan(p) is not plan


def test_timing_preview_includes_the_new_neighbour_without_retiring_root(tmp_path):
    from twobyteasr.studio.studio_timing_preview import CueTimingPreview
    app = QApplication.instance() or QApplication([])
    p = SubtitleProject(StudioMedia('sample.mp4', duration_ms=80000),
                        cues=[StudioCue(str(i), i*1000, i*1000+750, '原文') for i in range(75)])
    p.render_settings['_cue_domain'] = 'timeline'
    p = load_project(save_project(p, tmp_path / 'timing.2byteproj'), defer_caption_index=True)
    bind_studio_reader(p)
    timeline = SimpleNamespace(playhead_ms=3010, hidden_speakers=set())
    page = SimpleNamespace(project=p, timeline=timeline, selected_cue_id='3', _subtitle_track_visibility={})
    preview = SimpleNamespace(page=page, values={})
    original = CueTimingPreview.cue_at_playhead(preview)
    assert original.id == '3'
    preview.values = {'3': SimpleNamespace(start_ms=3200, end_ms=3700, speaker_id=original.speaker_id),
                      '2': SimpleNamespace(start_ms=2000, end_ms=3200, speaker_id=original.speaker_id)}
    assert CueTimingPreview.cue_at_playhead(preview).id == '2'
    assert not vars(p)['_formal_owner'].legacy


@pytest.mark.parametrize('stale', ['none', 'request', 'plan', 'position', 'intent', 'seek', 'closed'])
def test_idle_edl_rebind_never_steals_another_transport(monkeypatch, stale):
    plan, spec = object(), object()
    calls = []
    request = (plan, spec)
    video = SimpleNamespace(_navigation_visible=True, _paused=True, playback_intended=False,
                            _startup_state='READY', playback_source_dead=False, _seek_hold_active=False,
                            _buffered_play_pending=False, _play_intent_owner=lambda: 2 if stale == 'intent' else 1,
                            playback_position_snapshot=lambda: SimpleNamespace(exact_seek_pending=stale == 'seek'))
    page = SimpleNamespace(video=video, timeline=SimpleNamespace(playhead_ms=1251 if stale == 'position' else 1250),
                           _close_requested=stale == 'closed', project=object(), isVisible=lambda: True,
                           _sync_video_compositor=calls.append, _studio_trace=lambda *a, **kw: None)
    cut = SimpleNamespace(page=page, requested=object() if stale == 'request' else request,
                          bound=None, ready=(*request, 'sample.edl'), pending_start=None,
                          bind=lambda point: calls.append(('bind', point)) or True)
    monkeypatch.setattr(studio_cut_preview, 'playback_plan', lambda _: object() if stale == 'plan' else plan)
    studio_cut_preview.StudioCutPreview._bind_paused(cut, request, 1, 1250)
    assert calls == ([('bind', 1250), 1250] if stale == 'none' else [])
